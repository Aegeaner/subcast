"""The podcast episodes the cache holds, and picking one to play again.

A cached episode is the audio and transcript a run kept for it, plus the
metadata that says what it is: the show it belongs to and the date its feed
published it. Retention measures an item's lifetime by the newest file it
left, so an entry that is still here and has not reached the retention
cutoff is one that the next run would not drop.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import config, meta, retention
from .sources import Media
from .sources.podcast import FeedSource

PROMPT = "Play which? [number, Enter to stop] "

COMPLAINT = "    ?"

UNKNOWN_DATE = "—"

NO_ENTRIES = "    No cached podcasts."

NOTHING_CHOSEN = "    Nothing chosen."


@dataclass(frozen=True)
class Entry:
    """
    One cached podcast episode, with what the cache recorded about it.
    """

    source: str
    key: str
    title: str
    show: str
    published: float | None
    duration: float | None
    url: str
    touched: float

    def media(self) -> Media:
        """
        The item as playback needs it: audio already in the cache, and a
        position file under the same key.
        """

        return Media(
            source=self.source,
            key=self.key,
            title=self.title,
            url=self.url,
            kind="audio",
            duration=self.duration,
            stream=False,
            show=self.show,
            published=self.published,
        )


def entries(
    days: float | None = None,
) -> list[Entry]:
    """
    The cached podcast episodes whose cache lifetime has not expired,
    newest first.

    Only sources whose listings are podcast feeds are looked at: the cache
    also holds RTÉ programmes, BBC audio and YouTube videos, and those are
    not podcasts. An item counts as cached when its transcript is on disk,
    because that is the file a replay reuses; its metadata is what names the
    show and the publish date.
    """

    oldest = retention.cutoff(days)

    found: list[Entry] = []

    try:
        directories = sorted(config.CACHE_DIR.glob("*"))

    except OSError:
        return []

    for directory in directories:
        if not directory.is_dir() or not _is_podcast_source(directory.name):
            continue

        listings = _listings(directory)

        for key, files, touched in retention.items(directory):
            if touched < oldest:
                continue

            if not _has_transcript(key, files):
                continue

            entry = _entry(
                directory.name,
                key,
                touched,
                listings,
            )

            if entry is not None:
                found.append(entry)

    found.sort(
        key=lambda entry: (entry.published or 0.0, entry.touched),
        reverse=True,
    )

    return found


def _is_podcast_source(
    name: str,
) -> bool:
    """
    Whether a cache directory belongs to a source that lists podcast feeds.
    """

    from . import sources

    return isinstance(
        sources.by_name(name),
        FeedSource,
    )


def _has_transcript(
    key: str,
    files: list[Path],
) -> bool:
    """
    Whether the item's transcript is among the files the cache holds.
    """

    wanted = f"{key}.cues.json"

    return any(path.name == wanted for path in files)


def _entry(
    source: str,
    key: str,
    touched: float,
    listings: dict[str, dict],
) -> Entry | None:
    """
    One cached item's entry: what metadata knows about it, or what a kept
    listing says when the cache predates the metadata.
    """

    known = meta.read(
        source,
        key,
    )

    if known is not None and known.title.strip():
        return Entry(
            source=source,
            key=key,
            title=known.title,
            show=known.show,
            published=known.published,
            duration=known.duration,
            url=known.url,
            touched=touched,
        )

    listed = listings.get(key)

    if listed is None:
        return None

    title = listed.get("title")
    url = listed.get("url")

    if not isinstance(title, str) or not title.strip():
        return None

    show = listed.get("show")
    published = listed.get("published")
    duration = listed.get("duration")

    return Entry(
        source=source,
        key=key,
        title=title,
        show=show if isinstance(show, str) else "",
        published=(float(published) if isinstance(published, (int, float)) else None),
        duration=float(duration) if isinstance(duration, (int, float)) else None,
        url=url if isinstance(url, str) else "",
        touched=touched,
    )


def _listings(
    directory: Path,
) -> dict[str, dict]:
    """
    Every item a kept listing in one source's directory names, by its key.

    Read without the freshness check a menu applies: an old listing still
    says what an item is, and that is all this is asked for. A listing
    fetched since the metadata gained show and publish date carries both
    too, so it can stand in for metadata a cache predates.
    """

    found: dict[str, dict] = {}

    listings = directory / "listings"

    try:
        paths = sorted(listings.glob("*.json"))

    except OSError:
        return found

    for path in paths:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))

        except (OSError, ValueError):
            continue

        if not isinstance(raw, dict):
            continue

        for item in raw.get("items") or []:
            if not isinstance(item, dict):
                continue

            key = item.get("key")

            if isinstance(key, str) and key not in found:
                found[key] = item

    return found


def date_text(
    published: float | None,
) -> str:
    """
    The day an episode was published, in UTC, or a dash when the feed
    stated none.
    """

    if published is None:
        return UNKNOWN_DATE

    return datetime.fromtimestamp(
        published,
        tz=UTC,
    ).strftime("%Y-%m-%d")


def format_line(
    index: int,
    entry: Entry,
) -> str:
    """
    One row of the cached list: its date, the podcast it belongs to and
    its title.
    """

    show = entry.show or entry.source

    return f"  {index:>3}. {date_text(entry.published)}  {show} — {entry.title}"


def choose(
    found: list[Entry],
    ask: Callable[[str], str] | None = None,
    tell: Callable[[str], None] = print,
) -> Entry | None:
    """
    Ask which cached episode to play, or None when the answer was to stop.

    The prompt is one number; an empty answer, `q` or the end of the input
    leaves the cache unplayed. Anything else asks again rather than
    guessing at an entry.
    """

    reader = input if ask is None else ask

    while True:
        try:
            answer = reader(PROMPT)

        except EOFError:
            return None

        text = answer.strip()

        if not text or text.lower() in ("q", "quit"):
            return None

        if text.isdigit():
            number = int(text)

            if 1 <= number <= len(found):
                return found[number - 1]

        tell(COMPLAINT)
