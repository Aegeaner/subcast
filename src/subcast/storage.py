"""File writes that are safe to interrupt.

A cache file is replaced as a whole or not at all: a run killed between a
truncated write and a complete one must not leave the next run reading half a
transcript or half a downloaded item. Every writer stages into a temporary
file beside the target and renames it into place only after the bytes are on
disk. The temporary name keeps the item's key in front of its first dot, so
retention still groups an abandoned write with the item it belonged to
(`retention.items`).
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path


@contextmanager
def replacing(
    path: Path,
    suffix: str = ".part",
) -> Iterator[Path]:
    """
    A temporary file beside `path`, moved over `path` when the block ends.

    An exception discards the temporary file and leaves whatever was at
    `path` untouched. The caller writes and flushes the temporary file; the
    rename is what makes it visible.
    """

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    handle, name = tempfile.mkstemp(
        dir=path.parent,
        prefix=f"{path.name}.",
        suffix=suffix,
    )

    os.close(handle)

    temp = Path(name)

    try:
        yield temp

    except BaseException:
        _discard(temp)

        raise

    else:
        try:
            os.replace(temp, path)

        except BaseException:
            _discard(temp)

            raise


def write_bytes(
    path: Path,
    data: bytes,
    durable: bool = True,
) -> Path:
    """
    Replace `path` with `data`.
    """

    with (
        replacing(path) as temp,
        open(
            temp,
            "wb",
        ) as file,
    ):
        file.write(data)
        file.flush()

        if durable:
            os.fsync(file.fileno())

    return path


def write_text(
    path: Path,
    text: str,
    durable: bool = True,
) -> Path:
    """
    Replace `path` with UTF-8 `text`.
    """

    return write_bytes(
        path,
        text.encode("utf-8"),
        durable=durable,
    )


def _discard(
    path: Path,
) -> None:

    with suppress(OSError):
        path.unlink(missing_ok=True)
