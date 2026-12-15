"""Modern terminal interface: keys, rich screens, and the feed browser."""

from __future__ import annotations

import os
import select
import sys
import termios
import tty
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from typing import NamedTuple

from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import caching, feeds
from .captionbar import clock
from .sources import Media

# How long a key read waits before the caller can refresh notices or a
# background listing refresh.
POLL_SECONDS = 0.2

# The keys the menus understand.
UP = "up"
DOWN = "down"
ENTER = "enter"
ESC = "esc"
SPACE = "space"
CTRL_C = "ctrl_c"


class Action(NamedTuple):
    """What the feed browser chose to do next."""

    kind: str
    value: str = ""


class Keys:
    """Read single keys from a terminal in cbreak mode."""

    def __init__(self, stream=None) -> None:
        self.stream = stream or sys.stdin
        self._fd = self.stream.fileno()
        self._saved: list | None = None

    def __enter__(self) -> Keys:
        with suppress(OSError, ValueError):
            self._saved = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)
        return self

    def __exit__(self, *exc_info) -> None:
        if self._saved is not None:
            with suppress(OSError, ValueError):
                termios.tcsetattr(self._fd, termios.TCSADRAIN, self._saved)
            self._saved = None

    def read(self, timeout: float | None = None) -> str | None:
        """One key, or None when the timeout passes with no key."""

        ready, _, _ = select.select([self.stream], [], [], timeout)

        if not ready:
            return None

        first = os.read(self._fd, 1)

        if not first:
            return "eof"

        if first == b"\x03":
            raise KeyboardInterrupt

        if first == b"\x1b":
            return self._escape()

        if first in (b"\r", b"\n"):
            return ENTER

        if first == b" ":
            return SPACE

        if first == b"\t":
            return "tab"

        if first in (b"\x7f", b"\x08"):
            return "backspace"

        if first == b"\x04":
            return "eof"

        try:
            return first.decode("utf-8").lower()
        except UnicodeDecodeError:
            return "unknown"

    def _escape(self) -> str:
        ready, _, _ = select.select([self.stream], [], [], 0.03)

        if not ready:
            return ESC

        second = os.read(self._fd, 1)

        if second not in (b"[", b"O"):
            return ESC

        sequence = bytearray(second)

        while len(sequence) < 8:
            ready, _, _ = select.select([self.stream], [], [], 0.03)

            if not ready:
                break

            byte = os.read(self._fd, 1)
            sequence.extend(byte)

            if byte.isalpha() or byte == b"~":
                break

        mapping = {
            b"[A": UP,
            b"[B": DOWN,
            b"[C": "right",
            b"[D": "left",
            b"[H": "home",
            b"[F": "end",
            b"[1~": "home",
            b"[4~": "end",
            b"OA": UP,
            b"OB": DOWN,
            b"OC": "right",
            b"OD": "left",
            b"OH": "home",
            b"OF": "end",
        }

        return mapping.get(bytes(sequence), "unknown")


KeyReader = Callable[[float | None], str | None]


@contextmanager
def key_reader(keys: KeyReader | None) -> Iterator[KeyReader]:
    """Use the supplied key source, or the terminal's keyboard."""

    if keys is not None:
        yield keys

        return

    with Keys() as keyboard:
        yield keyboard.read


class LiveScreen:
    """A full-screen Rich view that redraws on demand."""

    def __init__(
        self,
        render: Callable[[], RenderableType],
        console: Console | None = None,
    ) -> None:
        self._render = render
        self.console = console or Console()
        self._live: Live | None = None

    def __enter__(self) -> LiveScreen:
        if self.console.is_terminal:
            self._live = Live(
                self._render(),
                console=self.console,
                screen=True,
                auto_refresh=False,
                transient=False,
            )
            self._live.start(refresh=True)

        else:
            self.console.print(self._render())

        return self

    def update(self) -> None:
        if self._live is not None:
            self._live.update(self._render(), refresh=True)

    def __exit__(self, *exc_info) -> None:
        if self._live is not None:
            self._live.stop()
            self._live = None


def feed_view(
    entries: list[feeds.Feed],
    selected: int,
    show_help: bool = False,
    notices: list[str] | None = None,
    help_text: str = "",
) -> RenderableType:
    """The renderable showing the saved feeds and the current selection."""

    table = Table(
        show_header=True,
        header_style="bold cyan",
        box=None,
        expand=True,
        padding=(0, 1),
    )
    table.add_column("", width=2)
    table.add_column("#", justify="right", style="dim", width=3)
    table.add_column("Name", style="bold")
    table.add_column("Source", style="magenta")
    table.add_column("URL", style="dim")

    for index, feed in enumerate(entries):
        selected_row = index == selected
        table.add_row(
            "▶" if selected_row else " ",
            str(index + 1),
            feed.name,
            feeds.source_of(feed.url) or "?",
            feed.url,
            style="bold black on cyan" if selected_row else "",
        )

    if entries:
        body: RenderableType = table

    else:
        body = Text(
            "No feeds saved yet. Press / and use /add <alias> <url>.",
            style="yellow",
        )

    parts: list[RenderableType] = [
        Panel(
            body,
            title="subcast — feeds",
            title_align="left",
            border_style="cyan",
        )
    ]

    if show_help and help_text:
        parts.append(
            Panel(
                Text(help_text.rstrip()),
                title="/help",
                title_align="left",
                border_style="dim",
            )
        )

    if notices:
        parts.append(
            Panel(
                Text("\n".join(notices[-3:])),
                title="notices",
                title_align="left",
                border_style="green",
            )
        )

    parts.append(
        Text(
            "↑/↓ or j/k move · Enter open · / command · ? help · q quit",
            style="dim",
        )
    )

    return Group(*parts)


@dataclass
class _FeedState:
    entries: list[feeds.Feed]
    selected: int = 0
    show_help: bool = False


def feed_menu(
    entries: list[feeds.Feed],
    jobs: caching.Caching | None = None,
    keys: KeyReader | None = None,
    console: Console | None = None,
    help_text: str = "",
) -> Action:
    """Choose a saved feed, enter command mode, or quit."""

    state = _FeedState(list(entries))
    notices: list[str] = []

    def render() -> RenderableType:
        return feed_view(
            state.entries,
            state.selected,
            state.show_help,
            notices,
            help_text,
        )

    with key_reader(keys) as read, LiveScreen(render, console) as screen:
        while True:
            try:
                key = read(POLL_SECONDS)

            except KeyboardInterrupt:
                return Action("quit")

            if key is None:
                if jobs is not None:
                    said = jobs.take_notes()

                    if said:
                        notices.extend(said)

                        while len(notices) > 3:
                            notices.pop(0)

                        screen.update()

                continue

            if key == CTRL_C:
                return Action("quit")

            if key in (UP, "k"):
                state.selected = max(0, state.selected - 1)

            elif key in (DOWN, "j"):
                last = max(0, len(state.entries) - 1)
                state.selected = min(last, state.selected + 1)

            elif key == "home":
                state.selected = 0

            elif key == "end":
                state.selected = max(0, len(state.entries) - 1)

            elif key == "r":
                state.entries = feeds.load()
                state.selected = 0

            elif key in ("?", "h"):
                state.show_help = not state.show_help

            elif key == "/":
                return Action("command")

            elif key in ("q", ESC):
                return Action("quit")

            elif key == ENTER:
                if state.entries:
                    return Action("feed", state.entries[state.selected].name)

                notices.append("No feeds saved yet; press / to add one.")

            else:
                try:
                    number = int(key)

                except (TypeError, ValueError):
                    pass

                else:
                    if 1 <= number <= len(state.entries):
                        state.selected = number - 1

            screen.update()


def episode_view(
    items: list[Media],
    selected: int,
    chosen: dict[int, bool],
    status: str = "",
) -> RenderableType:
    """The renderable showing a feed's episodes and what is marked."""

    table = Table(
        show_header=False,
        box=None,
        expand=True,
        padding=(0, 1),
    )
    table.add_column("", width=2)
    table.add_column("#", justify="right", style="dim", width=3)
    table.add_column("Title", style="bold")
    table.add_column("", style="green", width=7)
    table.add_column("Length", justify="right", style="dim", width=7)

    for index, item in enumerate(items):
        selected_row = index == selected
        mark = ""

        if index in chosen:
            mark = "cache" if chosen[index] else "play"

        table.add_row(
            "▶" if selected_row else " ",
            str(index + 1),
            item.title,
            mark,
            clock(item.duration) if item.duration else "",
            style=(
                "bold black on cyan"
                if selected_row
                else ("green" if index in chosen else "")
            ),
        )

    if not items:
        body: RenderableType = Text("This feed has no episodes.", style="yellow")

    else:
        body = table

    parts: list[RenderableType] = [
        Panel(
            body,
            title="Episodes",
            title_align="left",
            border_style="cyan",
        )
    ]

    if status:
        parts.append(Text(status, style="yellow"))

    picked = ", ".join(
        f"{index + 1}{'d' if download else ''}"
        for index, download in sorted(chosen.items())
    )

    if picked:
        parts.append(Text(f"Selected: {picked}", style="green"))

    parts.append(
        Text(
            "↑/↓ or j/k move · Enter play · Space pick · d cache · r refresh · q back",
            style="dim",
        )
    )

    return Group(*parts)
