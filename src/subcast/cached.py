"""The cached items the cache holds, and picking one to play or delete.

A cached item is the audio and transcript a run kept for it, plus the
metadata that says what it is: its title, the show or programme it belongs
to, and the date its feed published it when a feed states one. Retention
measures an item's lifetime by the newest file it left, so an entry that is
still here and has not reached the retention cutoff is one that the next
run would not drop.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from rich.console import Console

from . import config, meta, player, retention, sources, storage, ui
from .captionbar import clock
from .media import find_cached_audio
from .sources import Media, Segment
from .srt import read_cues

PROMPT = "Play which? [number, Enter to stop] "

# How long one read of the key screen waits before looking at the next key.
POLL_SECONDS = 0.25

# What a cached entry's play state is called in the list.
RESUME = "resume"
PLAYED = "played"

# The key that hides a played entry from the cached list.
DELETE = "d"

ONLY_PLAYED = "    Only played episodes can be deleted."

# Path parts that name the site's own structure rather than a show.
NOT_NAMES = frozenset(
    {
        "audio",
        "brand",
        "episode",
        "episodes",
        "gb",
        "ie",
        "news",
        "podcast",
        "podcasts",
        "public",
        "rss",
        "series",
        "shows",
        "us",
        "www",
    }
)

# A path segment that is an opaque id rather than a slug.
OPAQUE_RE = re.compile(r"^[0-9a-f]{8,}(?:-[0-9a-f-]+)?$", re.IGNORECASE)

COMPLAINT = "    ?"

UNKNOWN_DATE = "—"

NO_ENTRIES = "    No cached items."

NOTHING_CHOSEN = "    Nothing chosen."


@dataclass(frozen=True)
class Entry:
    """
    One cached item, with what the cache recorded about it.
    """

    source: str
    key: str
    title: str
    show: str
    published: float | None
    duration: float | None
    url: str
    touched: float
    resume: float | None = None
    played: bool = False

    def media(self) -> Media:
        """
        The item as playback needs it: audio already in the cache, the
        placed segments a replay renders again, and a position file under
        the same key.
        """

        directory = config.cache_dir(self.source)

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
            segments=_cached_segments(directory, self.key),
            cached=find_cached_audio(directory, self.key) is not None,
        )


def _cached_segments(
    directory: Path,
    key: str,
) -> tuple[Segment, ...]:
    """
    The placed segments a previous run saved for an item, as the segments
    a replay renders again.

    They are already aligned to the transcript, so their starts are exact
    and the render keeps them where they are rather than placing them a
    second time from metadata the cache no longer holds.
    """

    path = directory / f"{key}.segments.json"

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))

    except (OSError, ValueError):
        return ()

    if not isinstance(raw, list):
        return ()

    found: list[Segment] = []

    for item in raw:
        if not isinstance(item, dict):
            continue

        start = item.get("start")
        end = item.get("end")
        title = item.get("title")

        if not (
            isinstance(start, (int, float))
            and isinstance(end, (int, float))
            and isinstance(title, str)
        ):
            continue

        found.append(
            Segment(
                title=title,
                start=float(start),
                duration=max(0.0, float(end) - float(start)),
            )
        )

    return tuple(found)


def entries(
    days: float | None = None,
) -> list[Entry]:
    """
    The cached items whose cache lifetime has not expired, newest first.

    Every source the cache knows is looked at, so an episode kept with `d`
    is listed whatever source it came from. An item counts as cached when
    its transcript is on disk, because that is the file a replay reuses;
    its metadata is what names the show and the publish date.
    """

    oldest = retention.cutoff(days)

    found: list[Entry] = []

    try:
        directories = sorted(config.CACHE_DIR.glob("*"))

    except OSError:
        return []

    for directory in directories:
        if not directory.is_dir() or _source_for(directory.name) is None:
            continue

        listings = _listings(directory)
        entries_here: list[Entry] = []

        for key, files, touched in retention.items(directory):
            if touched < oldest:
                continue

            if not _has_transcript(key, files):
                continue

            if _hidden(key, files):
                continue

            entry = _entry(
                directory.name,
                key,
                touched,
                listings,
            )

            if entry is not None:
                entries_here.append(_with_play_state(entry, directory, key))

        found.extend(
            _enrich(
                directory.name,
                entries_here,
                listings,
            )
        )

    found.sort(
        key=lambda entry: (entry.published or 0.0, entry.touched),
        reverse=True,
    )

    return found


def _with_play_state(
    entry: Entry,
    directory: Path,
    key: str,
) -> Entry:
    """
    An entry with the play state its position and played files state.
    """

    positions = player.Positions(directory / key)

    return replace(
        entry,
        resume=(positions.start if positions.start > 0 else None),
        played=positions.played,
    )


def _source_for(
    name: str,
):
    """
    The source a cache directory belongs to.
    """

    return sources.by_name(name)


@dataclass(frozen=True)
class _Listed:
    """
    One item a kept listing names, and the listing URL it came from.
    """

    item: dict
    url: str


def _enrich(
    source_name: str,
    entries: list[Entry],
    listings: dict[str, _Listed],
) -> list[Entry]:
    """
    Name the show of an entry whose cache predates recorded show metadata.

    An item cached before metadata kept the channel title still has the
    listing URL it was chosen from. Reading that listing through its own
    source supplies the show, and the publish date when the feed states
    one; that is written into the item's metadata so the next run needs no
    network. When the listing cannot be read, a slug in its URL is used
    for display without writing it down.
    """

    needing: dict[str, list[Entry]] = {}

    for entry in entries:
        if entry.show:
            continue

        listed = listings.get(entry.key)

        if listed is None or not listed.url:
            continue

        needing.setdefault(listed.url, []).append(entry)

    if not needing:
        return entries

    source = _source_for(source_name)
    fetched = _fetch_listings(source, list(needing)) if source is not None else {}
    updated: dict[int, Entry] = {}

    for url, group in needing.items():
        by_key, title = fetched.get(url, ({}, ""))

        for entry in group:
            media = by_key.get(entry.key)
            show = entry.show
            published = entry.published
            duration = entry.duration
            real = False

            if media is not None:
                if media.show:
                    show = media.show
                    real = True

                if published is None and media.published is not None:
                    published = media.published
                    real = True

                if duration is None and media.duration is not None:
                    duration = media.duration

            if not show and title:
                show = title
                real = True

            if not show:
                show = _name_from_url(url)

            if (show, published, duration) == (
                entry.show,
                entry.published,
                entry.duration,
            ):
                continue

            changed = replace(
                entry,
                show=show,
                published=published,
                duration=duration,
            )
            updated[id(entry)] = changed

            if real:
                meta.remember(changed.media())

    return [updated.get(id(entry), entry) for entry in entries]


def _fetch_listings(
    source,
    urls: list[str],
) -> dict[str, tuple[dict[str, Media], str]]:
    """
    Read each listing a source names, in parallel when there is more than
    one, and answer its items by key and its title.
    """

    if len(urls) == 1:
        return {urls[0]: _fetch_listing(source, urls[0])}

    found: dict[str, tuple[dict[str, Media], str]] = {}

    with ThreadPoolExecutor(max_workers=min(8, len(urls))) as pool:
        jobs = {pool.submit(_fetch_listing, source, url): url for url in urls}

        for job in as_completed(jobs):
            found[jobs[job]] = job.result()

    return found


def _fetch_listing(
    source,
    url: str,
) -> tuple[dict[str, Media], str]:
    """
    One listing's items by key, or the title the listing calls itself.

    A failed read is not an error in the cached list: it means the URL
    slug stands in for the show this run.
    """

    try:
        items = source.episodes(url)

    except Exception:
        items = []

    if items:
        return {item.key: item for item in items}, items[0].show

    naming = getattr(
        source,
        "listing_title",
        None,
    )

    if naming is not None:
        try:
            title = naming(url)

        except Exception:
            title = ""

        if title:
            return {}, title

    return {}, ""


def _name_from_url(
    url: str,
) -> str:
    """
    A readable show name from a listing URL's slug, or "" when there is
    none.
    """

    try:
        path = urlsplit(url).path

    except ValueError:
        return ""

    for segment in reversed([part for part in path.split("/") if part]):
        low = segment.lower()

        if (
            "." in low
            or low in NOT_NAMES
            or low.isdigit()
            or (low.startswith("id") and low[2:].isdigit())
            or OPAQUE_RE.match(low)
        ):
            continue

        words = [word for word in re.split(r"[-_]+", segment) if word]

        return " ".join(word.capitalize() for word in words)

    return ""


def _hidden(
    key: str,
    files: list[Path],
) -> bool:
    """
    Whether the cached list was asked to hide this item.
    """

    wanted = f"{key}{config.HIDDEN_SUFFIX}"

    return any(path.name == wanted for path in files)


def _has_transcript(
    key: str,
    files: list[Path],
) -> bool:
    """
    Whether the item's transcript is among the files the cache holds and can
    still be read.
    """

    wanted = f"{key}.cues.json"

    found = [path for path in files if path.name == wanted]

    return bool(found) and read_cues(found[0]) is not None


def _entry(
    source: str,
    key: str,
    touched: float,
    listings: dict[str, _Listed],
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

    item = listed.item
    title = item.get("title")
    url = item.get("url")

    if not isinstance(title, str) or not title.strip():
        return None

    show = item.get("show")
    published = item.get("published")
    duration = item.get("duration")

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
) -> dict[str, _Listed]:
    """
    Every item a kept listing in one source's directory names, by its key.

    Read without the freshness check a menu applies: an old listing still
    says what an item is, and that is all this is asked for. A listing
    fetched since the metadata gained show and publish date carries both
    too, so it can stand in for metadata a cache predates.
    """

    found: dict[str, _Listed] = {}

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

        url = raw.get("url")
        listing_url = url if isinstance(url, str) else ""

        for item in raw.get("items") or []:
            if not isinstance(item, dict):
                continue

            key = item.get("key")

            if isinstance(key, str) and key not in found:
                found[key] = _Listed(
                    item,
                    listing_url,
                )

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


def was_played(
    entry: Entry,
) -> bool:
    """
    Whether an entry has been played at all: to the end or left partway.
    """

    return entry.played or bool(entry.resume and entry.resume > 0)


def hide(
    entry: Entry,
) -> bool:
    """
    Take an entry out of the cached list without deleting what it cached.

    Only an entry that was played, to the end or left partway, may be
    hidden: the key screen offers it to clear a listened episode from the
    list, and an unplayed one is not lost to a stray keypress. The audio
    and transcript stay where they are, so `/feed` still marks the item as
    cached and the retention sweep still chooses when the files go.
    """

    if not was_played(entry):
        return False

    target = config.cache_dir(entry.source) / (f"{entry.key}{config.HIDDEN_SUFFIX}")

    try:
        storage.write_text(target, "")

    except OSError:
        return False

    return True


def state_text(
    entry: Entry,
) -> str:
    """
    What the list says about an entry's play state: nothing for one not
    played yet, where playback left it, or that it was played to the end.
    """

    if entry.resume and entry.resume > 0:
        return f"{RESUME} {clock(entry.resume)}"

    if entry.played:
        return PLAYED

    return ""


def format_line(
    index: int,
    entry: Entry,
) -> str:
    """
    One row of the cached list: its date, the show it belongs to, its
    title and whether it has been played.
    """

    show = entry.show or entry.source
    state = state_text(entry)

    return f"  {index:>3}. {date_text(entry.published)}  {show} — {entry.title}" + (
        f"  [{state}]" if state else ""
    )


def _row(
    entry: Entry,
) -> ui.CachedRow:
    """
    One cached entry as the screen draws it.
    """

    state = state_text(entry)

    return ui.CachedRow(
        date=date_text(entry.published),
        show=entry.show or entry.source,
        title=entry.title,
        state=state,
        length=clock(entry.duration) if entry.duration else "",
        done=bool(state),
    )


def _rows(
    found: list[Entry],
) -> list[ui.CachedRow]:
    """
    The screen rows of a cached list.
    """

    return [_row(entry) for entry in found]


def uses_keys(
    ask: Callable[[str], str] | None = None,
    keys: ui.KeyReader | None = None,
) -> bool:
    """
    Whether the cached list opens as the key-driven screen rather than a
    numbered prompt.
    """

    if keys is not None:
        return True

    if ask is not None:
        return False

    return sys.stdin.isatty() and sys.stdout.isatty()


def choose(
    found: list[Entry],
    ask: Callable[[str], str] | None = None,
    tell: Callable[[str], None] = print,
    keys: ui.KeyReader | None = None,
    console: Console | None = None,
) -> Entry | None:
    """
    Ask which cached episode to play, or None when the answer was to stop.

    A terminal opens the arrow-key screen; pipes and an injected reader
    take one number, where an empty answer, `q` or the end of the input
    leaves the cache unplayed and anything else asks again.
    """

    if uses_keys(
        ask=ask,
        keys=keys,
    ):
        return choose_keys(
            found,
            keys=keys,
            console=console,
            tell=tell,
        )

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


def choose_keys(
    found: list[Entry],
    keys: ui.KeyReader | None = None,
    console: Console | None = None,
    tell: Callable[[str], None] = print,
) -> Entry | None:
    """
    Choose a cached episode from the arrow-key screen.

    Up and Down (or j/k) move the highlight; Enter plays the highlighted
    episode, and `d` hides a played episode from the cached list without
    deleting its cached audio or transcript, whether it was played to the
    end or left partway. Home and End jump to either end, a digit jumps
    to that entry, and `q`, Escape or Ctrl-C leaves the list. Ctrl-C
    raises to the caller so the shell can return to its prompt.
    """

    if not found:
        return None

    found = list(found)
    selected = 0
    status = ""
    screen_console = console or Console()

    def render():
        rows = max(1, screen_console.size.height - 4)

        return ui.cached_view(
            _rows(found),
            selected,
            status=status,
            visible=rows,
        )

    with ui.key_reader(keys) as read, ui.LiveScreen(render, screen_console) as screen:
        while True:
            key = read(POLL_SECONDS)

            if key is None:
                continue

            if key == ui.CTRL_C:
                raise KeyboardInterrupt

            elif key in (ui.UP, "k"):
                selected = max(0, selected - 1)

            elif key in (ui.DOWN, "j"):
                selected = min(len(found) - 1, selected + 1)

            elif key == "home":
                selected = 0

            elif key == "end":
                selected = len(found) - 1

            elif key in ("q", ui.ESC):
                tell("")

                return None

            elif key == ui.ENTER:
                return found[selected]

            elif key == DELETE:
                entry = found[selected]

                if not was_played(entry):
                    status = ONLY_PLAYED

                elif hide(entry):
                    del found[selected]

                    if not found:
                        tell("")

                        return None

                    selected = min(selected, len(found) - 1)
                    status = f"    Deleted: {entry.title}"

                else:
                    status = f"    Could not delete: {entry.title}"

            elif key.isdigit():
                number = int(key)

                if 1 <= number <= len(found):
                    selected = number - 1

            screen.update()
