"""Keeping items, and their subtitles, while the run goes on.

A `d` - a marked entry in a listing, or the key pressed while an item plays -
is a download and a hearing: minutes of work that goes into one queue, worked
through by a thread of its own. Asking never waits; a run that wants the
lines while it waits drains them itself (`cli.cache_notes`).

**One at a time, because the hearing is where the model is.** A download is
the quick part; a hearing loads a Whisper model of its own (`subtitles.
load_model` builds a fresh one per job rather than sharing an instance between
threads), so `3d 4d 5d` through a thread each would hold three models at once
and slow the machine to a crawl. The queue is what keeps it to one, and the
order asked for is the order kept.

**Asking twice is one job.** Two jobs for one item would be two writers of
`<id>.mp3` and `<id>.cues.json`, and the loser's half-written file is what a
later run would read. A second ask is answered from the item's own state -
queued, running or cached - instead of being queued again.

**The item being played is not in the queue.** Its captions are what the user
is watching, and a broadcast's have to be heard as they air, so nothing here
is allowed to hold them up: the run hands the player the queue's lines rather
than the queue itself.

**The lines are collected, not printed.** A player draws the caption block on
the same terminal a line from the worker would land on, so whoever owns the
screen drains them (`take_notes`) between redraws - and a run with nothing
playing drains what is left itself, so a message about an item that finished
after playback ended is still said.
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from .background import listening, say

# What the queue says, here because the queue is what knows the difference
# between the answers to an ask. The ask itself is printed where it is asked
# - the asker owns the screen at that moment - and the rest are collected for
# whoever owns the screen when the work gets to them.
ASKED = "    Caching: {title}"

GOING = "    This item is being cached already."

CACHED = "    This item is cached already."

FAILED = "    Caching failed: {reason}"

# One item's work: it downloads and hears however it likes, saying what it
# has to say through `background.say`, which is what lands in this queue's
# lines.
Work = Callable[[], None]

# What the queue remembers about one item between asks.
_QUEUED = "queued"
_RUNNING = "running"
_CACHED = "cached"
_FAILED = "failed"


@dataclass(frozen=True)
class Task:
    """
    One item the queue is working on or waiting to work on.
    """

    key: str
    title: str
    state: str
    progress: str


@dataclass(frozen=True)
class Status:
    """
    What the queue is doing right now, for the progress screen.
    """

    running: int
    queued: int
    threads: int
    worker: str
    tasks: tuple[Task, ...]


_SHARED: Caching | None = None
_SHARED_LOCK = threading.Lock()


def shared() -> Caching:
    """
    The queue this process keeps items in.

    A shell is one process with several commands in it, and a `d` in one of
    them can still be running when the command ends: the item is downloaded
    and heard while another command is open. So the queue is the process's
    rather than the run's - every command asks the same one, and whatever
    owns the screen says its lines.
    """

    global _SHARED

    with _SHARED_LOCK:
        if _SHARED is None:
            _SHARED = Caching()

        return _SHARED


class Caching:
    """
    The items this run is keeping, worked through one after another.

    `ask` is what a `3d` choice and the `d` key both call. Nothing waits for
    the queue: `ask` returns as soon as the item is queued, and `done_yet` /
    `wait` are for the run's own end, where the last line has to be said
    before the process leaves.
    """

    def __init__(self) -> None:

        self._lock = threading.Lock()
        self._lines: list[str] = []
        self._wanted: deque[tuple[str, Work]] = deque()
        self._asked: dict[str, str] = {}
        self._titles: dict[str, str] = {}
        self._progress: dict[str, str] = {}
        self._current: str | None = None
        self._thread: threading.Thread | None = None
        self._done = threading.Event()

        # Nothing asked for is nothing to wait for.
        self._done.set()

    def ask(
        self,
        key: str,
        title: str,
        work: Work,
    ) -> None:
        """
        Ask for an item to be kept, saying what became of the ask.

        An item already being kept is not queued twice, and one the cache
        holds is not queued at all. An item whose work failed is queued
        again: a download that would not come down is worth another go.
        """

        with self._lock:
            self._titles[key] = title

            state = self._asked.get(key)

            if state is None or state == _FAILED:
                self._wanted.append((key, work))

                self._asked[key] = _QUEUED

                self._done.clear()

                if self._thread is None:
                    worker = threading.Thread(
                        target=self._work_through,
                        daemon=True,
                        name="subcast-caching",
                    )

                    self._thread = worker

                    try:
                        worker.start()

                    except BaseException as error:
                        # A worker that could not start must not leave this
                        # item looking as though it were on its way.
                        self._thread = None
                        self._asked[key] = _FAILED
                        self._wanted.popleft()

                        if not self._wanted:
                            self._done.set()

                        line = FAILED.format(reason=error)

                    else:
                        line = ASKED.format(title=title)

                else:
                    line = ASKED.format(title=title)

            else:
                line = CACHED if state == _CACHED else GOING

        # Said now rather than collected: the asker is whoever owns the
        # screen - the run before it plays, or the player on the key - and
        # an ask that got no answer would read as a key that did nothing.
        # One write for the line, because the worker may already be printing
        # its own.
        say(line)

    def snapshot(self) -> Status:
        """
        The queue as the progress screen shows it: the running task, the
        queued ones, and whether the worker thread is alive.
        """

        with self._lock:
            tasks: list[Task] = []

            if self._current is not None:
                tasks.append(
                    Task(
                        key=self._current,
                        title=self._titles.get(self._current, self._current),
                        state=_RUNNING,
                        progress=self._progress.get(self._current, ""),
                    )
                )

            for key, _work in self._wanted:
                tasks.append(
                    Task(
                        key=key,
                        title=self._titles.get(key, key),
                        state=_QUEUED,
                        progress="",
                    )
                )

            worker = self._thread
            alive = worker is not None and worker.is_alive()

            return Status(
                running=1 if self._current is not None else 0,
                queued=len(self._wanted),
                threads=1 if alive else 0,
                worker=worker.name if alive and worker is not None else "",
                tasks=tuple(tasks),
            )

    def take_notes(self) -> list[str]:
        """
        What the work has to say, each line once.
        """

        with self._lock:
            taken, self._lines = self._lines, []

        return taken

    def done_yet(self) -> bool:
        """
        Whether everything asked for has been dealt with.
        """

        return self._done.is_set()

    def wait(
        self,
        timeout: float | None = None,
    ) -> bool:
        """
        Wait for the queue to empty, or for `timeout` seconds.

        True means the queue is empty.
        """

        return self._done.wait(timeout)

    def _work_through(self) -> None:
        """
        One item after another, for as long as there are any left.

        The thread is left behind when the queue empties, and the next ask
        starts another: an idle queue is a thread doing nothing, and the
        work is minutes away from being asked for again.

        Emptying the queue and clearing the worker happen under one lock
        acquisition: if they were two, an ask landing in between would see a
        worker that is leaving and queue work nothing would ever run, while
        marking the queue done. Whatever ends the thread also marks it done,
        because a worker that dies quietly is a run that waits for it forever
        - the one failure this must not have, since the run's own end is
        where its lines are said (`cli.cache_notes`).
        """

        current: str | None = None

        try:
            while True:
                with self._lock:
                    if not self._wanted:
                        self._thread = None
                        self._done.set()

                        return

                    current, work = self._wanted.popleft()

                    self._asked[current] = _RUNNING
                    self._current = current
                    self._progress.pop(current, None)

                try:
                    # The job's own output belongs to whoever owns the
                    # screen: the player drawing the block, the prompt
                    # waiting for the next command, or the run that is
                    # waiting for the work itself.
                    with listening(self._say_line, self._progress_line):
                        work()

                # Said, and the queue goes on: an item that will not come
                # down is one item, and the next one is waiting behind it.
                # Anything at all, not just an Exception: this thread has no
                # signals of its own to pass on, so whatever ended a piece
                # of work is that item's failure.
                except BaseException as error:  # noqa: BLE001
                    with self._lock:
                        self._asked[current] = _FAILED
                        self._current = None
                        self._progress.pop(current, None)
                        self._lines.append(FAILED.format(reason=error))

                else:
                    with self._lock:
                        self._asked[current] = _CACHED
                        self._current = None
                        self._progress.pop(current, None)

                current = None

        except BaseException as error:  # noqa: BLE001 - the worker owns the queue
            with self._lock:
                if current is not None:
                    self._asked[current] = _FAILED

                for queued_key, _work in self._wanted:
                    self._asked[queued_key] = _FAILED

                self._wanted.clear()
                self._current = None
                self._progress.clear()
                self._lines.append(FAILED.format(reason=error))
                self._thread = None
                self._done.set()

    def _say_line(
        self,
        line: str,
    ) -> None:

        with self._lock:
            self._lines.append(line)

    def _progress_line(
        self,
        line: str,
    ) -> None:

        with self._lock:
            if self._current is not None:
                self._progress[self._current] = line
