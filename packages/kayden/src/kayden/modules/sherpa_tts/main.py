"""Opt-in Sherpa-ONNX output; the existing Kokoro backend is not replaced."""

import queue
import threading

from kayden_runtime import KaydenModule
from kayden.support.conversation_attachments import output_offer
from kayden.support.audio import ensure_audio_ready, resolve_output_device
from kayden.support.logging import get_logger
from kayden.support.speech import ends_sentence, text_for_speech

from .engine import Engine


def _load_audio():
    try:
        import sounddevice
    except ModuleNotFoundError as error:
        if error.name != "sounddevice":
            raise
        raise RuntimeError("Install audio support with pip install 'kayden[voice-output]'") from error
    return sounddevice


def _drain(pending):
    while True:
        try:
            pending.get_nowait()
        except queue.Empty:
            return


class Module(KaydenModule):
    def offers(self):
        return (output_offer(self.send, self.status, self.interrupt, self.flush),)

    def status(self, message: str) -> None:
        pass

    def __init__(self, model_dir=None, speaker_id=3, speed=1.0, num_threads=2, device=None,
                 download_model=True, cache_dir=None):
        self.log = get_logger("Sherpa TTS")
        self.engine = Engine(model_dir, speaker_id, speed, num_threads,
                             download_model=download_model, cache_dir=cache_dir)
        self._device = device
        self._audio = None
        self._stream = None
        self._thread = None
        self._lifecycle_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._shutdown = threading.Event()
        self._generation = 0
        self._text = ""
        self._pending = queue.Queue(maxsize=64)
        self._pcm = queue.Queue(maxsize=8)
        self._current = None
        self._offset = 0

    def send(self, token):
        with self._state_lock:
            if self._shutdown.is_set():
                raise RuntimeError("speech output stopped")
            self._text += token
            ready = ends_sentence(self._text)
        if ready:
            self.flush()

    def flush(self):
        with self._state_lock:
            if self._shutdown.is_set():
                raise RuntimeError("speech output stopped")
            text = text_for_speech(self._text)
            self._text = ""
            generation = self._generation
        if not text:
            return
        self._ensure_started()
        with self._state_lock:
            if self._cancelled(generation):
                return
            try:
                self._pending.put_nowait((generation, text))
            except queue.Full as error:
                raise RuntimeError("speech sentence backlog is full") from error

    def _ensure_started(self):
        with self._lifecycle_lock:
            if self._shutdown.is_set():
                raise RuntimeError("speech output stopped")
            if self._thread is not None:
                return
            self._audio = _load_audio()
            ensure_audio_ready()
            device_index = resolve_output_device(device=self._device)
            stream = self._audio.OutputStream(
                samplerate=self.engine.sample_rate, channels=1, dtype="float32",
                device=device_index, blocksize=512, callback=self._play_audio,
            )
            self._stream = stream
            try:
                stream.start()
                self._thread = threading.Thread(target=self._worker, name="kayden-sherpa-tts", daemon=True)
                self._thread.start()
            except Exception:
                self._thread = None
                self._close_stream()
                raise

    def _cancelled(self, generation):
        return self._shutdown.is_set() or generation != self._generation

    def _queue_audio(self, generation, samples):
        if len(samples) == 0 or self._cancelled(generation):
            return
        # Native callbacks own their buffers. Keep our own copy for PortAudio.
        item = (generation, samples.copy())
        while not self._cancelled(generation):
            try:
                self._pcm.put(item, timeout=0.05)
                return
            except queue.Full:
                continue

    def _worker(self):
        try:
            while not self._shutdown.is_set():
                try:
                    generation, text = self._pending.get(timeout=0.05)
                except queue.Empty:
                    continue
                if self._cancelled(generation):
                    continue
                try:
                    self.engine.generate(
                        text, lambda samples: self._queue_audio(generation, samples),
                        lambda: self._cancelled(generation),
                    )
                except Exception:
                    self.log.exception("Sherpa speech synthesis failed")
        finally:
            self._close_stream()

    def _play_audio(self, outdata, frames, time_info, status):
        # Never wait for synthesis or call native stream lifecycle methods here.
        outdata.fill(0)
        with self._state_lock:
            if self._shutdown.is_set():
                return
            written = 0
            while written < frames:
                if self._current is None:
                    try:
                        generation, samples = self._pcm.get_nowait()
                    except queue.Empty:
                        break
                    if generation != self._generation:
                        continue
                    self._current, self._offset = samples, 0
                count = min(frames - written, len(self._current) - self._offset)
                outdata[written:written + count, 0] = self._current[self._offset:self._offset + count]
                written += count
                self._offset += count
                if self._offset == len(self._current):
                    self._current = None

    def _clear(self):
        self._generation += 1
        self._text = ""
        self._current = None
        self._offset = 0
        _drain(self._pending)
        _drain(self._pcm)

    def interrupt(self):
        with self._state_lock:
            self._clear()

    def _close_stream(self):
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                self.log.exception("Sherpa audio stream stop failed")
            try:
                stream.close()
            except Exception:
                self.log.exception("Sherpa audio stream close failed")

    def stop(self):
        with self._lifecycle_lock:
            with self._state_lock:
                self._shutdown.set()
                self._clear()
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=0.25)
        # A live synthesis worker still owns its native stream. Its finally
        # block closes it after cancellation reaches a native callback boundary.
