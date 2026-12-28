"""A lock between processes, for replacing files that belong together."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

# How long to wait for another run that is replacing its files. That takes it far less.
LOCK_SECONDS = 10.0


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
