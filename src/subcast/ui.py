"""Terminal key reader and the Rich episode screen."""

from __future__ import annotations

import os
import select
import sys
import termios
import tty
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass

from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .captionbar import clock
from .sources import Media

# The keys the episode picker understands.
UP = "up"
DOWN = "down"
ENTER = "enter"
ESC = "esc"
SPACE = "space"
CTRL_C = "ctrl_c"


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
            b"[H": "home",
            b"[F": "end",
            b"[1~": "home",
            b"[4~": "end",
            b"OA": UP,
            b"OB": DOWN,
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


def episode_view(
    items: list[Media],
    selected: int,
    chosen: dict[int, bool],
    status: str = "",
    visible: int | None = None,
    cached: set[int] | None = None,
) -> RenderableType:
    """The renderable showing a listing's episodes and what is marked."""

    table = Table(
        show_header=False,
        box=None,
        expand=True,
        padding=(0, 1),
    )
    table.add_column("", width=2)
    table.add_column("#", justify="right", style="dim", width=3)
    table.add_column(
        "Title",
        style="bold",
        no_wrap=True,
        overflow="ellipsis",
        ratio=1,
    )
    table.add_column("", style="green", width=7)
    table.add_column("Length", justify="right", style="dim", width=7)

    start = 0
    end = len(items)

    if visible is not None and len(items) > visible:
        visible = max(1, visible)
        start = min(max(0, selected - visible // 2), len(items) - visible)
        end = start + visible

    for index in range(start, end):
        item = items[index]
        selected_row = index == selected
        cached_here = bool(cached and index in cached)
        mark = ""

        if index in chosen:
            mark = ("✓ " if cached_here else "") + (
                "cache" if chosen[index] else "play"
            )

        elif cached_here:
            mark = "✓"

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
        parts.append(
            Text(
                status,
                style="yellow",
                no_wrap=True,
                overflow="ellipsis",
            )
        )

    picked = ", ".join(
        f"{index + 1}{'d' if download else ''}"
        for index, download in sorted(chosen.items())
    )

    if picked:
        parts.append(Text(f"Selected: {picked}", style="green"))

    parts.append(
        Text(
            "↑/↓ or j/k move · Enter play · Space pick · d cache · ✓ cached · "
            "r refresh · q back",
            style="dim",
            no_wrap=True,
            overflow="ellipsis",
        )
    )

    return Group(*parts)


@dataclass(frozen=True)
class CachedRow:
    """
    One cached episode as the screen draws it.
    """

    date: str
    show: str
    title: str
    state: str
    length: str
    done: bool = False


def cached_view(
    rows: list[CachedRow],
    selected: int,
    status: str = "",
    visible: int | None = None,
) -> RenderableType:
    """The renderable showing the cached items and their play state."""

    table = Table(
        show_header=False,
        box=None,
        expand=True,
        padding=(0, 1),
    )
    table.add_column("", width=2)
    table.add_column("#", justify="right", style="dim", width=3)
    table.add_column("Date", style="dim", width=10, no_wrap=True)
    table.add_column(
        "Podcast",
        style="cyan",
        max_width=30,
        no_wrap=True,
        overflow="ellipsis",
        ratio=1,
    )
    table.add_column(
        "Title",
        style="bold",
        no_wrap=True,
        overflow="ellipsis",
        ratio=2,
    )
    table.add_column(
        "State",
        style="yellow",
        width=12,
        no_wrap=True,
        overflow="ellipsis",
    )
    table.add_column("Length", justify="right", style="dim", width=7)

    start = 0
    end = len(rows)

    if visible is not None and len(rows) > visible:
        visible = max(1, visible)
        start = min(max(0, selected - visible // 2), len(rows) - visible)
        end = start + visible

    for index in range(start, end):
        row = rows[index]
        selected_row = index == selected

        table.add_row(
            "▶" if selected_row else " ",
            str(index + 1),
            row.date,
            row.show,
            row.title,
            row.state,
            row.length,
            style=(
                "bold black on cyan" if selected_row else ("dim" if row.done else "")
            ),
        )

    if not rows:
        body: RenderableType = Text("No cached items.", style="yellow")

    else:
        body = table

    parts: list[RenderableType] = [
        Panel(
            body,
            title="Cached items",
            title_align="left",
            border_style="cyan",
        )
    ]

    if status:
        parts.append(Text(status, style="yellow"))

    parts.append(
        Text(
            "↑/↓ or j/k move · Enter play · d delete played · q back",
            style="dim",
            no_wrap=True,
            overflow="ellipsis",
        )
    )

    return Group(*parts)
