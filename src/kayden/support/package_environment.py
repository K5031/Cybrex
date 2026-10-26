"""Serialize in-process environment edits with Python module construction.

Package requests already hold a routing lease: they must fail fast rather than
wait for a composition edit that may itself be waiting for that lease to drain.
This coordinates cooperative local operations, not external pip processes.
"""
from contextlib import contextmanager
import threading

_changes = threading.Lock()


@contextmanager
def package_changes(*, wait=True):
    if not _changes.acquire(blocking=wait):
        raise RuntimeError("another composition or package change is in progress; retry when it finishes")
    try:
        yield
    finally:
        _changes.release()
