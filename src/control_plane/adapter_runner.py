"""Bounded adapter invocation for the central execution engine.

Timed-out calls are not cancelled: Python cannot safely kill an arbitrary thread.
The caller receives an uncertain outcome and must never auto-retry that task.
A small concurrency cap prevents permanently hung adapters from spawning
unbounded worker threads.
"""
from queue import Empty, Queue
from threading import BoundedSemaphore, Thread


class AdapterTimeoutError(TimeoutError):
    """The caller deadline expired while the adapter may still be running."""


class AdapterCapacityError(RuntimeError):
    """All adapter worker slots are occupied, usually by stuck calls."""


class BoundedAdapterRunner:
    def __init__(self, max_workers=4):
        if type(max_workers) is not int or not 1 <= max_workers <= 32:
            raise ValueError("max_workers must be between 1 and 32.")
        self._slots = BoundedSemaphore(max_workers)

    def run(self, callback, *, timeout_seconds):
        if not callable(callback):
            raise TypeError("Adapter callback must be callable.")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not 0.1 <= timeout_seconds <= 120
        ):
            raise ValueError("Adapter timeout must be between 0.1 and 120 seconds.")
        if not self._slots.acquire(blocking=False):
            raise AdapterCapacityError("All trusted adapter workers are busy.")

        result_queue = Queue(maxsize=1)

        def invoke():
            try:
                result_queue.put((True, callback()))
            except BaseException as exc:
                result_queue.put((False, exc))
            finally:
                self._slots.release()

        worker = Thread(target=invoke, name="neha-tool-adapter", daemon=True)
        try:
            worker.start()
        except Exception:
            self._slots.release()
            raise
        try:
            succeeded, result = result_queue.get(timeout=float(timeout_seconds))
        except Empty:
            raise AdapterTimeoutError(
                "Adapter exceeded its deadline; completion is uncertain."
            ) from None
        if not succeeded:
            raise result
        return result
