"""For files that several processes or threads use: a lock, and waiting for Windows."""

import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path

# How long to wait for another run that is replacing its files. That takes it far less.
LOCK_SECONDS = 10.0
# How long to wait for a file that is being read or replaced at the same moment.
BUSY_SECONDS = 1.0


class LockError(Exception):
    """The lock cannot be taken. The message is written for the user."""


@contextmanager
def one_at_a_time(lock_file: Path) -> Iterator[None]:
    """Wait until no other process is in here, so that the files of two runs cannot mix.

    The lock is that of an empty SQLite database, which works the same on Windows and Linux. The
    system lets go of it when a process ends, however it ends, so the file itself can stay.
    """
    try:
        with closing(sqlite3.connect(lock_file, LOCK_SECONDS, isolation_level=None)) as lock:
            lock.execute("BEGIN EXCLUSIVE")
            yield
    except sqlite3.Error as error:
        raise LockError(f"cannot lock {lock_file}: {error}") from error


def when_free[Result](action: Callable[[], Result]) -> Result:
    """Read, replace or remove a file, and try again for a moment if that is not permitted.

    Windows refuses to replace or remove a file that is being read, and to read one that is being
    replaced. The page reads the results of an interview while the app writes them.
    """
    give_up = time.monotonic() + BUSY_SECONDS
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() >= give_up:  # such as one that is open in Excel
                raise
        time.sleep(0.02)
