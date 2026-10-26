"""Offline listening/latency probe: python -m kayden.modules.sherpa_tts --help."""

import argparse
from array import array
import json
import math
from pathlib import Path
import sys
import threading
import time
import wave

from kayden.support.speech import text_for_speech

from .engine import Engine
from .models import resolve_model


def probe(engine, text, output, cancel_after=None):
    """Write a new PCM WAV; measure callback latency without an audio device."""
    cancelled = threading.Event()
    requested = []
    first_audio = None
    sample_count = 0
    timer = None
    with Path(output).expanduser().open("xb") as raw, wave.open(raw, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(engine.sample_rate)
        started = time.perf_counter()

        def request_cancel():
            requested.append(time.perf_counter())
            cancelled.set()

        def on_audio(samples):
            nonlocal first_audio, sample_count
            if len(samples) == 0:
                return
            if first_audio is None:
                first_audio = time.perf_counter() - started
            pcm = array("h", (max(-32768, min(32767, round(float(x) * 32767))) for x in samples))
            if sys.byteorder != "little":
                pcm.byteswap()
            wav.writeframesraw(pcm.tobytes())
            sample_count += len(samples)

        if cancel_after is not None:
            timer = threading.Timer(cancel_after, request_cancel)
            timer.daemon = True
            timer.start()
        try:
            engine.generate(text, on_audio, cancelled.is_set)
        finally:
            ended = time.perf_counter()
            if timer is not None:
                timer.cancel()
                timer.join()
    if not sample_count and not cancelled.is_set():
        raise RuntimeError("Sherpa generated no audio")
    duration = sample_count / engine.sample_rate
    elapsed = ended - started
    return {
        "output": str(Path(output).expanduser().resolve()),
        "sample_rate": engine.sample_rate,
        "first_audio_seconds": first_audio,
        "synthesis_seconds": elapsed,
        "audio_seconds": duration,
        "real_time_factor": elapsed / duration if duration else None,
        "cancelled": cancelled.is_set(),
        "cancel_return_seconds": max(0.0, ended - requested[0]) if requested else None,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Set up the voice model or generate a listening WAV; no audio device needed.")
    parser.add_argument("--model-dir", help="Use an existing local bundle instead of downloading the default")
    parser.add_argument("--speaker-id", type=int, default=3, help="3 is af_heart in the v1.0 multilingual bundle")
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--num-threads", type=int, default=2)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", help="New WAV path; existing files are never overwritten")
    action.add_argument("--install-model", action="store_true", help="Download/cache the default model without generating audio")
    parser.add_argument("--cache-dir", help="Override the module's XDG cache directory")
    parser.add_argument("--offline", action="store_true", help="Forbid downloads; use a completed cache or --model-dir")
    parser.add_argument("--yes", action="store_true", help="Consent to a first-use download (~400 MB) without a prompt")
    parser.add_argument("--cancel-after", type=float, help="Request cooperative cancellation after this many seconds")
    parser.add_argument("--text", default="Hello! This is a local speech test. Can I pronounce University College London clearly?")
    args = parser.parse_args(argv)
    if args.cancel_after is not None and (not math.isfinite(args.cancel_after) or args.cancel_after <= 0):
        parser.error("--cancel-after must be finite and greater than zero")
    text = text_for_speech(args.text)
    if not text:
        parser.error("--text must contain speakable text")

    def confirm_download():
        if args.yes:
            return True
        if not sys.stdin.isatty():
            raise RuntimeError("Model download needs consent. Re-run with --yes, or use --offline / --model-dir")
        try:
            return input("Download the default voice model once (~400 MB)? [y/N] ").strip().lower() in {"y", "yes"}
        except EOFError:
            return False

    setup = {"download_model": not args.offline, "cache_dir": args.cache_dir,
             "confirm_download": confirm_download}
    try:
        if args.install_model:
            print(resolve_model(args.model_dir, **setup))
            return
        engine = Engine(args.model_dir, args.speaker_id, args.speed, args.num_threads, **setup)
        result = probe(engine, text, args.output, args.cancel_after)
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
