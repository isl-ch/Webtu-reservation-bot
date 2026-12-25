"""One poller per database, including manual and system boot launches."""

from contextlib import contextmanager
import fcntl
from pathlib import Path


@contextmanager
def single_instance(database_path: Path):
    lock_path = database_path.resolve().with_suffix(".bot.lock")
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("A WebEtu bot process is already running for this database") from None
        yield
