"""Choosing what to play out of a long listing."""

from __future__ import annotations

import select
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from rich.console import Console

from . import ui
from .background import Background
from .captionbar import clock
from .sources import Media

PROMPT = "Play which? [3, 5-7, 3d to download, all, r to refresh, Enter to stop] "

COMPLAINT = "    ?"

# What a selection writes after an entry to ask for it to be downloaded
# into the cache with its subtitles rather than played.
DOWNLOAD = "d"

# The key that asks the source again; the menu is redrawn when it answers.
REFRESH = "r"

REFRESHING = "    Refreshing the listing..."

TOO_SOON = "    Nothing to refresh: this listing was just fetched."

# How long one read of the prompt waits before the caller gets a turn: short
# enough that a refresh landing mid-question is noticed, long enough that
# waiting costs nothing.
POLL_SECONDS = 0.25

# What a background job has to say while the menu owns the terminal. The
# queue's lines cannot be printed from the worker without landing in the
# middle of the screen, so the caller lends the picker a way to take them and
# the menu says the latest one in its status line.
_NOTES: ContextVar[Callable[[], list[str]] | None] = ContextVar(
    "subcast-picker-notes",
    default=None,
)

# Whether a listing entry is already in the cache, asked when the menu opens
# and again when background work reports a line.
_CACHED: ContextVar[Callable[[Media], bool] | None] = ContextVar(
    "subcast-picker-cached",
    default=None,
)


@contextmanager
def observing(
    notes: Callable[[], list[str]],
    cached: Callable[[Media], bool] | None = None,
) -> Iterator[None]:
    """
    Drain `notes` into the menu's status line while the picker is open, and
    mark the entries `cached` answers True for.

    Context-local so the picker's call shape stays the same for every caller,
    including tests that replace it, while the run with a cache queue hands
    it the queue's `take_notes` and the cache check.
    """

    notes_token = _NOTES.set(notes)
    cached_token = _CACHED.set(cached)

    try:
        yield

    finally:
        _NOTES.reset(notes_token)
        _CACHED.reset(cached_token)


def take_notes() -> list[str]:
    """
    What the background job has said since the menu last looked.
    """

    source = _NOTES.get()

    return source() if source is not None else []


def cached_entries(
    items: list[Media],
) -> set[int]:
    """
    The indexes of the entries already in the cache.
    """

    check = _CACHED.get()

    if check is None:
        return set()

    return {index for index, item in enumerate(items) if check(item)}


def listing_line(
    index: int,
    media: Media,
    cached: bool = False,
) -> str:
    """
    One entry of a listing, the way --list and the picker print it.
    """

    duration = clock(media.duration) if media.duration else ""
    state = "  [cached]" if cached else ""

    return (
        f"  {index:>3}. {media.title}" + state + (f"  [{duration}]" if duration else "")
    )


def parse_selection(
    selection: str,
    count: int,
) -> list[tuple[int, bool]] | None:
    """
    The entries a selection names, each with whether it was marked for
    download.

    `3`, `2,5-7` and `all` are selections, and a `d` after any of them marks
    that entry for the cache rather than for playback: `3d` is the third
    entry downloaded with its subtitles, `2d,5` is the second downloaded
    and the fifth played, and `3d,3` is the third downloaded - a mark on any
    mention of an entry is a mark on the entry. An empty one is nothing at
    all. A selection that cannot be read - a word, a backwards range, a
    number that is not in the listing - comes back as None, so the caller
    can ask again rather than guess.
    """

    text = selection.strip().lower()

    if not text:
        return []

    chosen: dict[int, bool] = {}

    for part in text.split(","):
        part = part.strip()

        if not part:
            continue

        download = part.endswith(DOWNLOAD)

        body = part[:-1] if download else part

        if body == "all":
            for number in range(count):
                chosen[number] = chosen.get(number, False) or download

            continue

        first, dash, last = body.partition("-")

        if not first.strip().isdigit():
            return None

        start = int(first)
        end = start

        if dash:
            if not last.strip().isdigit() or int(last) < start:
                return None

            end = int(last)

        for number in range(start, end + 1):
            if not 1 <= number <= count:
                return None

            chosen[number - 1] = chosen.get(number - 1, False) or download

    return sorted(chosen.items())


def read_line(
    prompt: str,
    timeout: float = POLL_SECONDS,
) -> str | None:
    """
    A line typed at the prompt, or None when none arrived in time.

    The terminal hands over a line when Enter is pressed, so asking again
    loses nothing; an empty prompt writes nothing, which is how a question
    that is already on screen is left where it is.
    """

    if prompt:
        sys.stdout.write(prompt)
        sys.stdout.flush()

    readable, _, _ = select.select(
        [sys.stdin],
        [],
        [],
        timeout,
    )

    if not readable:
        return None

    line = sys.stdin.readline()

    if not line:
        raise EOFError

    return line.rstrip("\n")


def start_refresh(
    again: Callable[[], Background[list[Media]]] | None,
    tell: Callable[[str], None],
    quiet: bool = False,
) -> Background[list[Media]] | None:
    """
    Begin another fetch of the listing.

    `again` is what makes one: the menu uses it when it opens on a cached
    listing, and again whenever `r` is pressed, so a listing that was
    fetched a moment ago can still be asked about. Opening the menu says
    nothing when there is nothing to fetch; pressing `r` then does.
    """

    if again is None:
        if not quiet:
            tell(TOO_SOON)

        return None

    job = again()
    job.start()

    tell(REFRESHING)

    return job


def answer_at(
    ask: Callable[[str], str | None],
    prompt: str,
) -> str | None:
    """
    One read of the prompt. End of input counts as an empty answer, which
    is the same as walking away.
    """

    try:
        return ask(prompt)

    except EOFError:
        return ""


def erase(
    lines: int,
) -> None:
    """
    Take back the lines the menu occupies, so redrawing it does not push
    everything above out of the window.

    The cursor is brought to the start of the first of them before the
    screen is cleared from there: a walk up keeps the column it was in, and
    a clear that starts mid-line leaves the head of that line with the
    redrawn menu written after it.

    Only where the terminal can be asked to: redirected output keeps its
    plain, append-only shape.
    """

    if lines <= 0 or not sys.stdout.isatty():
        return

    sys.stdout.write(f"\x1b[{lines}A\r\x1b[J")

    sys.stdout.flush()


class Screen:
    """
    The rows the menu has put on the screen, so it can take back exactly
    those and redraw.

    Every row the menu writes, and every answer the terminal echoed back,
    moves the cursor down one; erasing fewer rows than that leaves the head
    of the old menu above the redrawn one, and the numbering the user reads
    then names entries the menu no longer holds. Counted per row and not
    per entry, because the refresh's own line, a complaint and the echo of
    an answer all sit between the entries and the prompt.

    A line the terminal wraps is counted as the one row the menu asked for,
    so an entry wider than the window still leaves a redraw short: what is
    counted is the rows the menu wrote, not the rows the terminal used.
    """

    def __init__(
        self,
        tell: Callable[[str], None],
    ) -> None:

        self._tell = tell
        self._rows = 0

    def line(
        self,
        text: str,
    ) -> None:
        """
        One row of the menu, and the cursor a row further down.
        """

        self._tell(text)
        self._rows += 1

    def listing(
        self,
        items: list[Media],
        cached: set[int] | None = None,
    ) -> None:
        """
        The entries, numbered from one.
        """

        for index, media in enumerate(items, start=1):
            self.line(
                listing_line(
                    index,
                    media,
                    cached=bool(cached and index - 1 in cached),
                )
            )

    def echoed(self) -> None:
        """
        An answer was read, which the terminal echoed onto the next row.
        """

        self._rows += 1

    def take_back(self) -> None:
        """
        Erase what has been written since this was last called.
        """

        erase(self._rows)

        self._rows = 0


def choose(
    items: list[Media],
    again: Callable[[], Background[list[Media]]] | None = None,
    ask: Callable[[str], str | None] = read_line,
    tell: Callable[[str], None] = print,
    keys: ui.KeyReader | None = None,
    console: Console | None = None,
) -> list[tuple[Media, bool]]:
    """
    Print a listing and ask which entries to play.

    What comes back is each chosen entry with whether it was marked `d`: a
    marked one is the caller's to download into the cache with its
    subtitles, an unmarked one to play.

    `again` fetches the listing afresh: one is started as the menu opens,
    and the menu is redrawn with what it found, so a cached list is never
    what the user is left looking at. Pressing `r` starts another, and
    redraws the menu under the message. The numbering always means what is
    on screen, so an answer can never land on entries that were not there
    when it was typed.

    An empty answer, Ctrl-D or a listing with nothing in it plays nothing,
    so browsing a long channel costs no more than the listing itself.
    """

    if not items:
        return []

    if keys is not None or (
        ask is read_line and sys.stdin.isatty() and sys.stdout.isatty()
    ):
        return choose_keys(
            items,
            again=again,
            tell=tell,
            keys=keys,
            console=console,
        )

    displayed = items
    screen = Screen(tell)
    current = start_refresh(again, screen.line, quiet=True)
    cached = cached_entries(displayed)

    screen.listing(displayed, cached)

    while True:
        answer = answer_at(ask, PROMPT)

        while answer is None:
            current, found, note = collect(current)
            notices = take_notes()

            if note is not None or notices:
                screen.take_back()

                if found:
                    displayed = found

                if notices or found:
                    cached = cached_entries(displayed)

                for notice in notices:
                    screen.line(notice)

                if note is not None:
                    screen.line(note)

                screen.listing(displayed, cached)

                break

            answer = answer_at(ask, "")

        if answer is None:
            continue

        screen.echoed()

        if answer.strip().lower() == REFRESH:
            screen.take_back()

            current = start_refresh(again, screen.line)

            cached = cached_entries(displayed)

            screen.listing(displayed, cached)

            continue

        picked = parse_selection(
            answer,
            len(displayed),
        )

        if picked is not None:
            return [(displayed[index], download) for index, download in picked]

        screen.line(COMPLAINT)


def choose_keys(
    items: list[Media],
    again: Callable[[], Background[list[Media]]] | None = None,
    tell: Callable[[str], None] = print,
    keys: ui.KeyReader | None = None,
    console: Console | None = None,
) -> list[tuple[Media, bool]]:
    """
    Choose episodes from a live, key-driven Rich menu.

    Up and Down move the highlight; Enter plays the highlighted item, or
    the selected set when Space or `d` has marked entries. `d` marks the
    highlighted entry for the cache, Space toggles it for playback, `r`
    refreshes, and `q`, Escape or Ctrl-C leaves the listing. Ctrl-C raises
    to the caller so it can step back to the shell prompt.
    """

    displayed = list(items)
    selected = 0
    chosen: dict[int, bool] = {}
    cached = cached_entries(displayed)
    status = ""
    current: Background[list[Media]] | None = None
    screen_console = console or Console()

    def begin_refresh(quiet: bool = False) -> None:
        nonlocal current, status

        if again is None:
            if not quiet:
                status = TOO_SOON.strip()

            return

        job = again()
        job.start()
        current = job
        status = REFRESHING.strip()

    def render():
        rows = max(1, screen_console.size.height - 6)

        return ui.episode_view(
            displayed,
            selected,
            chosen,
            status,
            visible=rows,
            cached=cached,
        )

    begin_refresh(quiet=True)

    with ui.key_reader(keys) as read, ui.LiveScreen(render, screen_console) as screen:
        while True:
            notices = take_notes()

            if notices:
                status = notices[-1].strip()
                cached = cached_entries(displayed)

            key = read(POLL_SECONDS)

            if key is None:
                current, found, note = collect(current)

                if note is not None:
                    displayed = found or displayed
                    selected = min(selected, len(displayed) - 1)
                    chosen.clear()
                    cached = cached_entries(displayed)
                    status = note.strip()

                elif not notices:
                    continue

            elif key == ui.CTRL_C:
                raise KeyboardInterrupt

            elif key in (ui.UP, "k"):
                selected = max(0, selected - 1)

            elif key in (ui.DOWN, "j"):
                selected = min(max(0, len(displayed) - 1), selected + 1)

            elif key == "home":
                selected = 0

            elif key == "end":
                selected = max(0, len(displayed) - 1)

            elif key in (ui.SPACE, " "):
                if selected in chosen:
                    del chosen[selected]

                else:
                    chosen[selected] = False

            elif key == DOWNLOAD:
                if chosen.get(selected) is True:
                    del chosen[selected]

                else:
                    chosen[selected] = True

            elif key == REFRESH:
                chosen.clear()
                cached = cached_entries(displayed)
                begin_refresh()

            elif key in ("q", ui.ESC):
                tell("")

                return []

            elif key == ui.ENTER:
                if chosen:
                    return [
                        (displayed[index], download)
                        for index, download in sorted(chosen.items())
                    ]

                if displayed:
                    return [(displayed[selected], False)]

                return []

            elif key.isdigit():
                number = int(key)

                if 1 <= number <= len(displayed):
                    selected = number - 1

            screen.update()


def collect(
    current: Background[list[Media]] | None,
) -> tuple[Background[list[Media]] | None, list[Media] | None, str | None]:
    """
    What a running refresh has to say: the entries it found, and the line
    the menu says about them.

    The first two being None means keep waiting, and the last is a line to
    write above the redrawn menu rather than under it, where the redraw
    would have to count it. A failure is a line like any other, so the menu
    goes on with what it has and `r` is still there to try again.
    """

    if current is None:
        return None, None, None

    failure = current.failure_message()

    if failure is not None:
        return None, None, failure

    if not current.done_yet():
        return current, None, None

    found = current.value() or []

    return None, found, f"    Refreshed: {len(found)} item(s)"
