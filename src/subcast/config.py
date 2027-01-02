"""Filesystem locations and defaults."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

SAVE_DIR = Path("~/Videos").expanduser()

# Audio and subtitles kept for replay: a --subs run has to download the
# episode anyway, and transcribing it twice would be wasteful.
CACHE_DIR = (
    Path(os.environ.get("XDG_CACHE_HOME") or "~/.cache").expanduser() / "subcast"
)

# How long a run keeps what it cached. The audio, the transcript heard from
# it and the files written beside it are the tool's own copy of an item, so
# the next run drops the whole of it once it has gone untouched for longer
# than this (`retention.sweep`).
RETENTION_DAYS = 7

# What the user chose rather than what the tool remembers: the feeds list.
CONFIG_DIR = (
    Path(os.environ.get("XDG_CONFIG_HOME") or "~/.config").expanduser() / "subcast"
)

# Whisper model used by --subs when none is given.
DEFAULT_WHISPER_MODEL = "small.en"

# How much of a listing a menu shows when --limit is not given: enough to
# choose from, and little enough that opening a channel that has thousands
# of videos is not a wait. --limit 0 asks for the whole listing, and
# SUBSCAST_LIMIT changes what the default is.
DEFAULT_LIST_LIMIT = 30

LIST_LIMIT_ENVIRONMENT = "SUBSCAST_LIMIT"


def feeds_path() -> Path:
    """
    Where the saved feeds live.

    Outside the checkout on purpose: the feeds are the one thing here that
    is the user's rather than the tool's.
    """

    return CONFIG_DIR / "feeds.json"


def list_limit() -> int:
    """
    How much of a listing a menu shows: DEFAULT_LIST_LIMIT, or whatever
    SUBSCAST_LIMIT says. A setting that cannot be read is the default
    rather than an error - it is not worth refusing to play over.
    """

    try:
        return max(
            int(
                os.environ.get(
                    LIST_LIMIT_ENVIRONMENT,
                    "",
                )
            ),
            0,
        )

    except ValueError:
        return DEFAULT_LIST_LIMIT


# Whether a key can be a file name as it stands, and how much of one may be
# kept before a digest is used to tell long keys apart.
_SAFE_CACHE_KEY = re.compile(r"^[A-Za-z0-9._-]+$")
# A marker beside an item's files that takes the item out of the `/cached`
# list without deleting its audio or transcript. It is grouped with the
# item by retention, so it goes when the item's lifetime ends.
HIDDEN_SUFFIX = ".hidden"
# A marker beside an item's files that lists it in `/cached`: the item was
# asked for with `d`, rather than only cached while it played. It is grouped
# with the item by retention, so it goes when the item's lifetime ends.
KEPT_SUFFIX = ".kept"
MAX_CACHE_KEY = 160
CACHE_KEY_DIGEST = 12


def cache_key(
    key: str,
) -> str:
    """
    The file-name component an item's key is stored under.

    An item's key comes from its source - a podcast guid can be a URL - and
    every cache file is one plain name inside its source's directory. A key
    that is already safe is left alone so existing caches keep their names;
    one that had to be changed carries a digest of the original, so two keys
    cannot collapse onto one item's files.
    """

    key = key or "item"

    safe = key if _SAFE_CACHE_KEY.match(key) and not key.startswith(".") else ""

    if not safe:
        safe = "".join(
            character
            if character.isascii() and (character.isalnum() or character in "._-")
            else "_"
            for character in key
        ).lstrip(".")

    if not safe:
        safe = "_"

    if safe != key or len(safe) > MAX_CACHE_KEY:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:CACHE_KEY_DIGEST]

        safe = f"{safe[: MAX_CACHE_KEY - CACHE_KEY_DIGEST - 1]}_{digest}"

    return safe


def cache_dir(
    source: str,
) -> Path:
    """
    Where a source keeps cached audio, transcripts and subtitles.
    """

    return CACHE_DIR / source


def save_dir(
    source: str,
) -> Path:
    """
    Where --save puts finished episodes, one directory per source.
    """

    return SAVE_DIR / source
