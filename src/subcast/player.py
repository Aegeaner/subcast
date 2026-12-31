"""Playback through mpv."""

from __future__ import annotations

import json
import select
import shutil
import socket
import subprocess
import tempfile
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from . import meta, storage, ytdlp
from .background import say
from .meta import Streams
from .subtitles import GrowingCaptions, PendingSubtitles

# How often where an item got to is written down. Often enough that a run
# cut short costs seconds, rarely enough to leave the socket alone.
SAVE_SECONDS = 5.0

# How often to look while subtitles are still being prepared: the file is
# usually seconds away, and attaching it late is worse than asking often.
SUBTITLES_POLL_SECONDS = 0.5

# How the event loop paces the work that is not driven by an mpv event:
# the caption block redraw, a broadcast's reading edge, and the fallback
# tick that lets a cache note, a checkpoint or a child's exit be noticed.
CAPTION_TICK_SECONDS = 0.15
LIVE_TICK_SECONDS = 0.2
EVENT_TICK_SECONDS = 0.5

# A request that gets no answer in this long is treated as lost rather
# than blocking playback on a socket that stopped talking.
IPC_TIMEOUT = 2.0

# Asking mpv to quit is polite first: it is given this long to leave on its
# own before it is terminated, and the same again before it is killed.
QUIT_GRACE_SECONDS = 2.0
STOP_POLL_SECONDS = 0.05

# mpv opens its IPC socket before it will take a file, and answers a
# command that arrives in between with "error running command": measured,
# commands sent the moment the socket appears were refused 17 times out
# of 30, and the same command a moment later always worked. A run whose
# captions were ready before playback began asks on its first poll, which
# is inside that window, so a refusal is asked about again rather than
# left as a run that plays without its captions.
ATTACH_TRIES = 3
ATTACH_PAUSE = 0.2

# Reaching within this much of the end counts as watched: resuming there
# would start at the credits.
FINISHED_SECONDS = 15.0

# mpv's exit code for "the file passed to mpv couldn't be played". A stream
# that fails this way gets one more go: YouTube hands out signed URLs that
# answer 403 from time to time - a fresh extraction is what cures it, and
# mpv gives up on the first one.
LOAD_ERROR = 2

# A recording stalled for this long without a frame steps down one rung of
# the quality ladder and restarts at the same position. Startup and seeks
# do not count: only a stall after playback is under way.
ADAPTIVE_STALL_SECONDS = 5.0

# The status the session returns when it stopped playback for a lower
# quality; never reaches the command line because play_window restarts.
ADAPTIVE_DOWNGRADE = 75

# Heights a stalled video steps down through, highest first.
QUALITY_LADDER = (2160, 1440, 1080, 720, 480, 360, 240, 144)

# What mpv is asked for when only the sound of a broadcast is wanted. A live
# item has no audio-only format at all - its formats are muxed - so the
# cheapest one carrying sound is the cheapest way at the audio.
LIVE_AUDIO_FORMAT = "worstaudio/worst"

# How big the captions are drawn over a video, in mpv's own unit for
# `--sub-font-size`: the size in scaled pixels at a window height of 720,
# which mpv scales with the window from there. mpv's default is 38, and the
# captions are the reason the item was opened, so a run asks for more.
SUB_FONT_SIZE = 64

# What mpv's on-screen controller does while an item plays: kept on screen,
# out of the way until the mouse moves, or not drawn at all. It is the title
# bar of a window that has none - a compositor that does not decorate mpv
# (GNOME on Wayland) draws no title, and mpv hides its own the moment the
# mouse stops moving - so a run keeps it up and names the item with it.
OSC_VISIBILITY = "always"

# How much bigger mpv draws that controller (`osc-scalewindowed` and
# `osc-scalefullscreen` multiply the sizes it draws itself with; its own
# `--osd-font-size` is not what these are). Its title and clock are read at
# a glance, so they are drawn a third larger, in step with the captions.
OSC_SCALE = 1.33

# The key that asks for what is playing to be cached with its subtitles, and
# the message mpv sends back when it is pressed. mpv's own `d` binds a weak
# `cycle deinterlace`, and a binding made over IPC is stronger than a weak
# one, so the run's key is the one that runs.
CACHE_KEY = "d"

CACHE_MESSAGE = "subcast-cache"

# The browser's back key: mpv leaves Escape to fullscreen, so a player run
# binds it to quit the way `q` does. The binding is made over IPC and lives
# only for this run, leaving the user's own input configuration alone.
BACK_KEY = "ESC"

# How long a player's wait may run before it says what the cache work has
# said: short enough that a line lands while it is worth reading, long enough
# that waiting costs nothing.
CACHE_POLL_SECONDS = 0.5

# The three playback surfaces share one argv builder and one session; the
# mode is the only thing that says how the pictures and captions are drawn.
TERMINAL_AUDIO = "terminal-audio"
CAPTION_BAR = "captionbar"
WINDOW = "window"


@dataclass(frozen=True)
class BufferProfile:
    """
    How much of a stream mpv keeps ahead, and how it behaves when that
    runs short.

    Startup waits for nothing: `cache-pause-initial` stays off, so playback
    begins on the first frames while the buffer fills behind it. A stall
    then waits for `hysteresis_secs` to accumulate before resuming rather
    than stuttering on every frame. Byte limits bound what a long item can
    cost in memory.
    """

    name: str
    cache_secs: float
    readahead_secs: float
    max_bytes: str
    back_bytes: str
    hysteresis_secs: float
    pause_wait: float
    network_timeout: float | None = None

    def arguments(self) -> list[str]:
        arguments = [
            "--cache=yes",
            f"--cache-secs={self.cache_secs:g}",
            f"--demuxer-readahead-secs={self.readahead_secs:g}",
            f"--demuxer-max-bytes={self.max_bytes}",
            f"--demuxer-max-back-bytes={self.back_bytes}",
            "--cache-pause=yes",
            "--cache-pause-initial=no",
            f"--cache-pause-wait={self.pause_wait:g}",
            f"--demuxer-hysteresis-secs={self.hysteresis_secs:g}",
        ]

        if self.network_timeout is not None:
            arguments.append(f"--network-timeout={self.network_timeout:g}")

        return arguments


AUDIO_LOCAL = BufferProfile(
    name="audio-local",
    cache_secs=10,
    readahead_secs=10,
    max_bytes="64MiB",
    back_bytes="16MiB",
    hysteresis_secs=1,
    pause_wait=0.5,
)

AUDIO_NETWORK = BufferProfile(
    name="audio-network",
    cache_secs=30,
    readahead_secs=15,
    max_bytes="64MiB",
    back_bytes="16MiB",
    hysteresis_secs=2,
    pause_wait=1,
    network_timeout=30,
)

AUDIO_LIVE = BufferProfile(
    name="audio-live",
    cache_secs=20,
    readahead_secs=10,
    max_bytes="64MiB",
    back_bytes="16MiB",
    hysteresis_secs=2,
    pause_wait=1,
    network_timeout=15,
)

VIDEO_LOCAL = BufferProfile(
    name="video-local",
    cache_secs=10,
    readahead_secs=10,
    max_bytes="128MiB",
    back_bytes="32MiB",
    hysteresis_secs=2,
    pause_wait=1,
)

VIDEO_NETWORK = BufferProfile(
    name="video-network",
    cache_secs=60,
    readahead_secs=30,
    max_bytes="256MiB",
    back_bytes="64MiB",
    hysteresis_secs=3,
    pause_wait=2,
    network_timeout=30,
)

VIDEO_LIVE = BufferProfile(
    name="video-live",
    cache_secs=20,
    readahead_secs=15,
    max_bytes="128MiB",
    back_bytes="32MiB",
    hysteresis_secs=2,
    pause_wait=1,
    network_timeout=15,
)

BUFFER_PROFILES = {
    AUDIO_LOCAL.name: AUDIO_LOCAL,
    AUDIO_NETWORK.name: AUDIO_NETWORK,
    AUDIO_LIVE.name: AUDIO_LIVE,
    VIDEO_LOCAL.name: VIDEO_LOCAL,
    VIDEO_NETWORK.name: VIDEO_NETWORK,
    VIDEO_LIVE.name: VIDEO_LIVE,
}


def is_network(url: str | Path) -> bool:
    """
    Whether what plays comes over the network rather than from a file.
    """

    return str(url).startswith(("http://", "https://"))


def buffer_profile(
    mode: str,
    url: str | Path,
    live: bool = False,
    network: bool | None = None,
) -> BufferProfile:
    """
    The buffer a playback surface needs for this item.

    Live streams keep a shallower window than recordings so the player
    stays near the live edge, while still holding enough for the captions
    the broadcast is captioned from. Audio gets smaller byte bounds than
    video because it carries less per second.
    """

    if network is None:
        network = is_network(url)

    kind = "video" if mode == WINDOW else "audio"

    name = f"{kind}-live" if live else f"{kind}-network" if network else f"{kind}-local"

    return BUFFER_PROFILES[name]


def lower_quality(quality: int) -> int | None:
    """
    The next lower height on the ladder below `quality`, or None at the
    floor.
    """

    below = [height for height in QUALITY_LADDER if height < quality]

    return max(below) if below else None


@dataclass(frozen=True)
class QualityPolicy:
    """
    What picture and sound a run asks for.

    The page-extraction selector keeps the height cap and the protocol
    filter, which leaves yt-dlp's own ordering to rank codecs at one
    height - its default order is AV1, VP9, then H.264, the same order
    `meta.CODEC_SCORES` uses for resolved streams. Audio asks for the best
    sound, or the cheapest sound-carrying format for a broadcast.
    """

    quality: int = 1080

    def window_format(self) -> str:
        """
        The yt-dlp selector mpv is given for a video page.
        """

        cap = self.quality

        return (
            f"bestvideo[height<={cap}][protocol^=https]+bestaudio/"
            f"bestvideo[height<={cap}]+bestaudio/best"
        )

    def audio_format(self, live: bool = False) -> str:
        """
        The yt-dlp selector mpv is given when only the sound is played.
        """

        return LIVE_AUDIO_FORMAT if live else "bestaudio/best"

    def streams(
        self,
        media,
        audio_only: bool = False,
    ) -> Streams | None:
        """
        The streams a previous resolve can hand mpv, ranked the same way.
        """

        return meta.streams(
            media,
            None if audio_only else self.quality,
        )


@dataclass
class PlaybackReport:
    """
    What one playback attempt measured, for tuning and tests.

    Nothing here is sent anywhere. The values are what a run can use to
    compare a buffer policy or a quality choice against another: how long
    the first frame took, how often playback stopped for its buffer, and
    what was asked for.
    """

    profile: str = ""
    format: str = ""
    spawned_at: float | None = None
    connected_at: float | None = None
    loaded_at: float | None = None
    playback_at: float | None = None
    ended_at: float | None = None
    buffer_count: int = 0
    buffer_seconds: float = 0.0
    buffering_since: float | None = None
    end_reason: str = ""
    error: str = ""

    def start_attempt(self) -> None:
        self.spawned_at = time.monotonic()
        self.connected_at = None
        self.loaded_at = None
        self.playback_at = None
        self.ended_at = None
        self.buffer_count = 0
        self.buffer_seconds = 0.0
        self.buffering_since = None
        self.end_reason = ""
        self.error = ""

    def mark_connected(self) -> None:
        self.connected_at = time.monotonic()

    def mark_loaded(self) -> None:
        self.loaded_at = time.monotonic()

    def mark_playback(self) -> None:
        if self.playback_at is None:
            self.playback_at = time.monotonic()

    def buffering(
        self,
        active: bool,
        now: float | None = None,
    ) -> None:
        when = time.monotonic() if now is None else now

        if active and self.buffering_since is None:
            self.buffering_since = when
            self.buffer_count += 1

        elif not active and self.buffering_since is not None:
            self.buffer_seconds += max(when - self.buffering_since, 0.0)
            self.buffering_since = None

    def mark_ended(self, reason: str) -> None:
        self.end_reason = reason
        self.ended_at = time.monotonic()

    @property
    def time_to_first_play(self) -> float | None:
        if self.spawned_at is None or self.playback_at is None:
            return None

        return max(self.playback_at - self.spawned_at, 0.0)

    def summary(self) -> str:
        first = self.time_to_first_play

        return (
            f"profile={self.profile} format={self.format} "
            f"ttff={first if first is not None else 'n/a'} "
            f"buffers={self.buffer_count} "
            f"buffered={self.buffer_seconds:.2f}s "
            f"end={self.end_reason or 'unknown'}"
        )


@dataclass(frozen=True)
class MpvEvent:
    """
    One thing mpv sent on its own account.

    mpv sends property changes and file lifecycle events without being
    asked, and a key binding is a `client-message`; keeping all of them
    rather than only the key's is what lets the session react instead of
    polling.
    """

    name: str
    data: Any = None
    property: str = ""
    reason: str = ""
    error: str = ""
    args: tuple[str, ...] = ()


def _event(message: dict) -> MpvEvent:
    return MpvEvent(
        name=str(message.get("event") or ""),
        data=message.get("data"),
        property=str(message.get("name") or ""),
        reason=str(message.get("reason") or ""),
        error=str(message.get("error") or ""),
        args=tuple(str(argument) for argument in message.get("args") or ()),
    )


class CacheWork(NamedTuple):
    """
    What a run has for the item playing: what its `d` key asks for, and the
    lines the cache work has to say.

    Both belong to the run rather than to the player: the key asks the same
    queue a marked entry goes into, and where the lines come from is that
    queue. The player is what says them, because the caption block is drawn
    on the terminal they would otherwise land in.
    """

    press: Callable[[], None] | None
    notes: Callable[[], list[str]]


def retry_load_error(
    play: Callable[[], int],
    again: Callable[[], int] | None = None,
) -> int:
    """
    Run an mpv attempt, giving a stream it could not load one more go.

    Only mpv's own "couldn't be played" is retried: quitting normally, a bad
    option, or Ctrl-C all come back with their own status. `again` is what
    the second attempt runs instead - for a run that was given stream URLs,
    the same command with the page URL, which mpv resolves for itself.
    """

    status = play()

    if status != LOAD_ERROR:
        return status

    print(
        "    mpv could not load that stream; trying once more...",
        flush=True,
    )

    return (again or play)()


def mpv_path() -> str:
    """
    Absolute path to mpv, or a RuntimeError explaining it is missing.
    """

    mpv = shutil.which("mpv")

    if not mpv:
        raise RuntimeError("mpv was not found in PATH.")

    return mpv


class Positions:
    """
    Where an item got to, so the next run can pick it up from there.

    Keyed by the item rather than by its URL: a source whose stream URL is
    signed and short-lived (RTÉ) would never match its own last position,
    the way mpv's watch-later files do.
    """

    def __init__(
        self,
        stem: Path,
        resume: bool = True,
    ) -> None:

        self.path = stem.with_suffix(".position")
        self.played_path = stem.with_suffix(".played")

        self.start = self._read() if resume else 0.0
        self._finished = self.played

    @property
    def played(self) -> bool:
        """
        Whether this item has been played to the end at least once.
        """

        try:
            return self.played_path.exists()

        except OSError:
            return False

    def _read(self) -> float:

        try:
            seconds = float(self.path.read_text().strip())

        except (OSError, ValueError):
            return 0.0

        return max(seconds, 0.0)

    def update(
        self,
        seconds: float,
        duration: float | None = None,
        eof: bool = False,
    ) -> None:
        """
        Write down where playback is up to, unless the item has ended:
        reaching the end should not resume at the credits next time.

        `start` is kept in step with what was written, so a retry in this
        same run resumes from the latest checkpoint rather than from where
        the item first started.
        """

        if eof or (duration and seconds >= duration - FINISHED_SECONDS):
            if not self._finished or self.path.exists():
                self.clear()
                self.mark_played()

            self._finished = True
            self.start = 0.0

            return

        self._finished = False

        seconds = max(seconds, 0.0)

        self.start = seconds

        with suppress(OSError):
            storage.write_text(
                self.path,
                f"{seconds:.1f}\n",
                durable=False,
            )

    def clear(self) -> None:

        with suppress(OSError):
            self.path.unlink()

    def mark_played(self) -> None:

        try:
            if self.played_path.exists():
                return

            self.played_path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            self.played_path.touch()

        except OSError:
            # Forgetting that an item was played is a poor reason to stop
            # playback.
            pass


def start_arguments(
    positions: Positions | None,
) -> list[str]:
    """
    The mpv option that picks an item up where it was left.
    """

    if positions is None or positions.start <= 0:
        return []

    return [f"--start={positions.start:.1f}"]


class Ipc:
    """
    mpv's JSON IPC: requests answered in order, and events kept as they
    arrive.

    Requests are bounded by a deadline so a socket that stops answering
    cannot hang playback, and every event mpv sends while a request is
    outstanding is queued rather than dropped. The player session drives
    this with `poll`, reading property changes and file events instead of
    asking for them on a timer.
    """

    def __init__(self, path: Path) -> None:

        self.socket = socket.socket(socket.AF_UNIX)

        self.socket.connect(str(path))

        self.buffer = b""
        self.request_id = 0
        self._property_id = 0
        self._events: list[MpvEvent] = []
        self._closed = False

    def get(
        self,
        name: str,
        timeout: float = IPC_TIMEOUT,
    ):
        """
        A property's value, or None when mpv has no answer to give - which
        is what an unavailable property is, and what a dead socket is.

        Every mpv reply carries an `error` field, and "success" is what it
        says when it is answering: reading that field as a verdict rather
        than as its value is what made this return None for every property
        there is, which quietly turned resumes and end-of-file detection
        into no-ops.
        """

        message = self._request(
            ["get_property", name],
            timeout,
        )

        if message is None or message.get("error") not in (None, "success"):
            return None

        return message.get("data")

    def command(
        self,
        *command: str,
        timeout: float = IPC_TIMEOUT,
    ) -> str | None:
        """
        Run a command, returning what mpv said went wrong, or None.
        """

        message = self._request(
            list(command),
            timeout,
        )

        if message is None:
            return "mpv is not answering"

        error = message.get("error")

        if error in (None, "success"):
            return None

        return str(error)

    def observe(
        self,
        name: str,
        timeout: float = IPC_TIMEOUT,
    ) -> str | None:
        """
        Ask mpv to report changes to a property as events.
        """

        self._property_id += 1

        message = self._request(
            [
                "observe_property",
                self._property_id,
                name,
            ],
            timeout,
        )

        if message is None:
            return "mpv is not answering"

        error = message.get("error")

        if error in (None, "success"):
            return None

        return str(error)

    def poll(
        self,
        timeout: float = 0.0,
    ) -> list[MpvEvent]:
        """
        Events mpv sent, waiting up to `timeout` for the first one.

        Everything already queued is returned, followed by whatever else
        is readable without waiting, so one slow tick drains a burst of
        property changes together.
        """

        deadline = time.monotonic() + max(timeout, 0.0)

        if not self._events:
            line = self._read_line(deadline)

            if line is not None:
                self._keep_message(line)

        while True:
            line = self._read_ready()

            if line is None:
                break

            self._keep_message(line)

        events = self._events
        self._events = []

        return events

    def messages(
        self,
        timeout: float = 0.0,
    ) -> list[list[str]]:
        """
        The `client-message` events mpv has sent, each as its arguments.

        Kept for callers that only care about a key binding; other events
        stay queued for `poll`.
        """

        kept: list[list[str]] = []

        for event in self.poll(timeout):
            if event.name == "client-message":
                kept.append(list(event.args))
            else:
                self._events.append(event)

        return kept

    def _request(
        self,
        command: list,
        timeout: float,
    ) -> dict | None:

        self.request_id += 1

        request_id = self.request_id

        request = {
            "command": command,
            "request_id": request_id,
        }

        deadline = time.monotonic() + max(timeout, 0.0)

        try:
            payload = json.dumps(request) + "\n"

        except (TypeError, ValueError):
            return None

        if not self._send(
            payload,
            deadline,
        ):
            return None

        while True:
            line = self._read_line(deadline)

            if line is None:
                return None

            try:
                message = json.loads(line)

            except ValueError:
                continue

            if message.get("request_id") == request_id:
                return message

            if "event" in message:
                self._events.append(_event(message))

    def _send(
        self,
        line: str,
        deadline: float,
    ) -> bool:
        data = line.encode()

        while data:
            remaining = deadline - time.monotonic()

            try:
                _, writable, _ = select.select(
                    [],
                    [self.socket],
                    [],
                    max(remaining, 0.0),
                )

            except (OSError, ValueError):
                return False

            if not writable:
                return False

            try:
                sent = self.socket.send(data)

            except OSError:
                return False

            if not sent:
                return False

            data = data[sent:]

        return True

    def _read_line(
        self,
        deadline: float,
    ) -> str | None:

        while b"\n" not in self.buffer:
            if self._closed:
                return None

            remaining = deadline - time.monotonic()

            try:
                readable, _, _ = select.select(
                    [self.socket],
                    [],
                    [],
                    max(remaining, 0.0),
                )

            except (OSError, ValueError):
                return None

            if not readable:
                return None

            try:
                chunk = self.socket.recv(4096)

            except OSError:
                return None

            if not chunk:
                self._closed = True
                return None

            self.buffer += chunk

        line, _, self.buffer = self.buffer.partition(b"\n")

        return line.decode(
            "utf-8",
            "replace",
        )

    def _read_ready(self) -> str | None:
        if b"\n" not in self.buffer:
            if self._closed:
                return None

            try:
                readable, _, _ = select.select(
                    [self.socket],
                    [],
                    [],
                    0,
                )

            except (OSError, ValueError):
                return None

            if not readable:
                return None

            try:
                chunk = self.socket.recv(4096)

            except OSError:
                return None

            if not chunk:
                self._closed = True
                return None

            self.buffer += chunk

            if b"\n" not in self.buffer:
                return None

        line, _, self.buffer = self.buffer.partition(b"\n")

        return line.decode(
            "utf-8",
            "replace",
        )

    def _keep_message(self, line: str) -> None:

        try:
            message = json.loads(line)

        except ValueError:
            return

        if "event" in message:
            self._events.append(_event(message))

    def close(self) -> None:

        with suppress(OSError):
            self.socket.close()


def connect(
    socket_path: Path,
    timeout: float = 10.0,
) -> Ipc | None:
    """
    The IPC client, once mpv has opened its end of the socket.
    """

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if socket_path.exists():
            try:
                return Ipc(socket_path)

            except OSError:
                pass

        if time.monotonic() >= deadline:
            break

        time.sleep(0.05)

    return None


def bind_back(client: Ipc) -> None:
    """
    Make Escape stop playback the way `q` does.

    In the lists `q`, Escape and Ctrl-C all step back one screen, so the
    player binds Escape to the same quit action instead of leaving it to
    mpv's fullscreen binding.
    """

    problem: str | None = "mpv is starting"

    for attempt in range(ATTACH_TRIES):
        problem = client.command(
            "keybind",
            BACK_KEY,
            "quit",
        )

        if problem is None:
            return

        if attempt + 1 < ATTACH_TRIES:
            time.sleep(ATTACH_PAUSE)

    print(
        f"    mpv would not bind {BACK_KEY} to stop playback ({problem}).",
        flush=True,
    )


def socket_directory() -> Path:
    """
    A private directory for this run's IPC socket: a stale socket from an
    earlier run must not be mistaken for this run's mpv.
    """

    return Path(tempfile.mkdtemp(prefix="subcast-"))


class CacheKey:
    """
    `d`: the key that puts the item being played into the cache.

    The binding is made over IPC as playback starts, rather than written
    into an input file, so nothing of the user's own mpv configuration is
    replaced. mpv is what runs the key - its window and the terminal it was
    started from both give it the press - and it reports the press back
    through the same socket as a `client-message`, which is the only way a
    key the window took ever reaches the run.
    """

    def __init__(
        self,
        client,
        work: CacheWork | None = None,
    ) -> None:

        self._client = client
        self._work = work

        if work is None or work.press is None:
            return

        problem = client.command(
            "keybind",
            CACHE_KEY,
            f"script-message {CACHE_MESSAGE}",
        )

        if problem is not None:
            print(
                f"    mpv would not bind {CACHE_KEY} ({problem}); "
                "what plays cannot be cached with a key.",
                flush=True,
            )

    def press(self) -> bool:
        """
        Run what the key asks for, if this run has anything to ask.
        """

        if self._work is None or self._work.press is None:
            return False

        self._work.press()

        return True

    def drain_notes(self) -> list[str]:
        """
        The cache work's latest lines, for the owner of the screen to say.
        """

        if self._work is None:
            return []

        return self._work.notes()

    def wait(
        self,
        seconds: float,
    ) -> bool:
        """
        Spend `seconds` waiting: keep what plays if the key was pressed, and
        say what the cache work has to say.

        This is the standalone wait used by tests and by callers that do
        not own an event loop; the session polls the same events itself.
        """

        if self._work is None:
            time.sleep(seconds)

            return False

        said = False
        deadline = time.monotonic() + seconds

        while True:
            step = max(
                min(
                    deadline - time.monotonic(),
                    CACHE_POLL_SECONDS,
                ),
                0.0,
            )

            if self._work.press is not None:
                for message in self._client.messages(step):
                    if message[:1] == [CACHE_MESSAGE]:
                        self.press()
                        said = True

            elif step > 0:
                time.sleep(step)

            for line in self.drain_notes():
                say(line)

                said = True

            if time.monotonic() >= deadline:
                return said


def stop_process(
    process,
    socket_path: Path | None = None,
) -> None:
    """
    End mpv politely, then firmly, then without asking again.

    A running player is first asked to quit over its own IPC, which lets
    it flush and leave with its usual status. If it has not gone after
    that, it is terminated, and only a process that ignores both is
    killed.
    """

    if process.poll() is not None:
        return

    if socket_path is not None:
        client = connect(
            socket_path,
            timeout=0.3,
        )

        if client is not None:
            with suppress(Exception):
                client.command("quit")

            client.close()

    deadline = time.monotonic() + QUIT_GRACE_SECONDS

    while process.poll() is None and time.monotonic() < deadline:
        time.sleep(STOP_POLL_SECONDS)

    if process.poll() is not None:
        return

    process.terminate()

    deadline = time.monotonic() + QUIT_GRACE_SECONDS

    while process.poll() is None and time.monotonic() < deadline:
        time.sleep(STOP_POLL_SECONDS)

    if process.poll() is not None:
        return

    kill = getattr(
        process,
        "kill",
        None,
    )

    if kill is not None:
        kill()

    else:
        process.terminate()

    process.wait()


def run_mpv(
    command: list[str],
    positions: Positions | None = None,
    subtitles: PendingSubtitles | None = None,
    rebuild: Callable[[], list[str]] | None = None,
    cache: CacheWork | None = None,
    observer=None,
    report: PlaybackReport | None = None,
    adaptive: bool = False,
) -> int:
    """
    Play through mpv, remembering where the item gets to, handing it the
    subtitles once they are ready, and caching it if the key is pressed.

    `rebuild` builds the command again for a retry, which is what a run
    holding signed stream URLs wants. `observer` is the terminal caption
    block, when that is how playback is drawn; the session drives it from
    the same event loop as the mpv connection.
    """

    def play() -> int:

        return _run_once(
            command,
            positions,
            subtitles,
            cache,
            observer,
            report,
            adaptive,
        )

    def refresh() -> int:

        return _run_once(
            rebuild(),
            positions,
            subtitles,
            cache,
            observer,
            report,
            adaptive,
        )

    return retry_load_error(
        play,
        again=(refresh if rebuild is not None else None),
    )


def _run_once(
    command: list[str],
    positions: Positions | None = None,
    subtitles: PendingSubtitles | None = None,
    cache: CacheWork | None = None,
    observer=None,
    report: PlaybackReport | None = None,
    adaptive: bool = False,
) -> int:

    directory = socket_directory()

    socket_path = directory / "mpv.sock"

    if report is not None:
        report.start_attempt()

    full = [
        *command,
        f"--input-ipc-server={socket_path}",
        *start_arguments(positions),
    ]

    process = subprocess.Popen(full)

    try:
        return follow(
            process,
            socket_path,
            positions,
            subtitles,
            cache,
            observer=observer,
            report=report,
            adaptive=adaptive,
        )

    finally:
        stop_process(
            process,
            socket_path,
        )

        shutil.rmtree(
            directory,
            ignore_errors=True,
        )


def attach_subtitles(
    client,
    subtitles: PendingSubtitles,
) -> bool:
    """
    Hand mpv the subtitles a job has finished, once. False means they are
    still being worked out, and the caller should ask again.

    mpv takes an external file mid-playback with `sub-add`, which is what
    makes playing first possible at all: the file's own timings are what
    they are, so the captions line up from the moment they arrive.
    """

    if not subtitles.done_yet():
        return False

    failure = subtitles.failure_message()

    if failure is not None:
        print(failure, flush=True)

        return True

    prepared = subtitles.value()

    if prepared is None:
        return True

    problem = client.command(
        "sub-add",
        str(prepared.srt_path),
        "select",
    )

    # A refusal this early is mpv not being ready rather than the file
    # being wrong (see ATTACH_TRIES), so the same file is offered again.
    for _attempt in range(ATTACH_TRIES - 1):
        if problem is None:
            break

        time.sleep(ATTACH_PAUSE)

        problem = client.command(
            "sub-add",
            str(prepared.srt_path),
            "select",
        )

    if problem is not None:
        print(
            f"    mpv would not take the subtitles ({problem}).",
            flush=True,
        )

    return True


def settled_live(
    subtitles: PendingSubtitles,
) -> GrowingCaptions | None:
    """
    The captions a preparation turned into, when they are made while the
    item plays - a broadcast's, or a file's being heard - once the resolve
    is done.

    Until then there is nothing to hand mpv either way, and a video that
    was not a broadcast gets its subtitle file the way it always has.
    """

    if not subtitles.done_yet():
        return None

    value = subtitles.value()

    return value if isinstance(value, GrowingCaptions) else None


_UNSET = object()


class LiveView:
    """
    mpv's side of captions that arrive while the item plays: where it has
    read up to, and the captions that have landed since the last look.

    `cache-time` is the position mpv has read up to, which is the audio
    being captured at that moment - the one reading that says where a piece
    of it belongs, because the audio of a broadcast carries no clock of its
    own. A source that does not report it leaves the playback position,
    which is the same thing less mpv's own buffer.
    """

    def __init__(
        self,
        client,
        live: GrowingCaptions,
    ) -> None:

        self.client = client
        self.live = live
        self.attached = False
        self.reported = False

        # Nothing has been handed to mpv yet, whatever the job has already
        # heard: the first look is what attaches it.
        self.revision = 0

        # The capture begins when something is watching the broadcast: an
        # item prepared for later has nothing playing to be in step with.
        live.start()

    def pass_over(
        self,
        position=_UNSET,
        edge=_UNSET,
    ) -> None:
        """
        One look: sample the live edge, say what went wrong once, and hand
        the captions over when there are new ones.

        The session passes the property values it already received as
        events; a caller that has none leaves them out and they are read
        once.
        """

        if edge is _UNSET:
            edge = self.client.get("demuxer-cache-time")

        if position is _UNSET:
            position = self.client.get("time-pos")

        seen = edge if edge is not None else position

        if seen is not None:
            self.live.sample(
                time.monotonic(),
                float(seen),
            )

        for note in self.live.take_notes():
            print(note, flush=True)

        if not self.reported:
            failure = self.live.failure_message()

            if failure is not None:
                self.reported = True

                print(failure, flush=True)

        revision = self.live.revision()

        if revision == self.revision:
            return

        self.revision = revision

        if revision == 0:
            # Nothing has been said yet, so there is no file to hand over.
            return

        if self.attached:
            problem = self.client.command("sub-reload")

            if problem is None:
                return

            print(
                f"    mpv would not read the live captions again ({problem}).",
                flush=True,
            )

            return

        problem = self.client.command(
            "sub-add",
            str(self.live.srt_path),
            "select",
        )

        if problem is None:
            self.attached = True

            return

        print(
            f"    mpv would not take the live captions ({problem}).",
            flush=True,
        )


# What mpv says when a stream failed in a way another attempt can cure.
# Anything else - a local file that is not there, a bad option - is not
# retried, because the same attempt would fail the same way.
TRANSIENT_ERROR_MARKERS = (
    "failed to open",
    "failed to recognize",
    "http error",
    "connection",
    "timed out",
    "timeout",
    "network",
    "ssl",
    "tls",
    "unexpected end",
    "eof",
    "server",
    "403",
    "429",
    "502",
    "503",
    "504",
)


def transient_failure(message: str) -> bool:
    """
    Whether a playback failure looks like a stream that another attempt
    could load.
    """

    text = message.casefold()

    if not text:
        return True

    return any(marker in text for marker in TRANSIENT_ERROR_MARKERS)


def follow(
    process,
    socket_path: Path,
    positions: Positions | None,
    subtitles: PendingSubtitles | None = None,
    cache: CacheWork | None = None,
    observer=None,
    report: PlaybackReport | None = None,
    adaptive: bool = False,
) -> int:
    """
    Drive one mpv process from its IPC events until it exits or the item
    is finished.

    The session owns the control loop: it observes the properties it
    needs instead of asking for them on a timer, keeps every event mpv
    sends, checkpoints the position on transitions as well as on a wall
    clock, marks an item played when mpv reaches its end and asks mpv to
    quit so `keep-open` cannot leave the run sitting at the credits.
    `observer`, when given, is the terminal caption block: it begins when
    the subtitles settle and is redrawn from the same loop.
    """

    client = connect(socket_path)

    if client is None:
        if observer is not None:
            print(
                "    Could not reach mpv over IPC; captions will not be drawn.",
                flush=True,
            )

        return process.wait()

    if report is not None:
        report.mark_connected()

    bind_back(client)

    key = CacheKey(client, cache)

    for name in (
        "time-pos",
        "duration",
        "eof-reached",
        "pause",
        "paused-for-cache",
        "demuxer-cache-time",
    ):
        client.observe(name)

    if observer is not None:
        client.observe("mute")

    waiting = subtitles is not None

    begun = observer is None or subtitles is None

    live: GrowingCaptions | None = None
    view: LiveView | None = None

    position: float | None = None
    duration: float | None = None
    edge: float | None = None
    muted = False
    paused = False
    buffering = False
    buffered_since: float | None = None

    seen: set[str] = set()
    finished = False
    ending_status: int | None = None
    quit_requested = False
    checkpoint_due = False
    last_saved = time.monotonic()
    last_saved_position: float | None = None
    reported_failure = False

    def save(eof: bool = False) -> None:
        nonlocal last_saved, last_saved_position

        if positions is None:
            return

        if eof:
            positions.update(
                position if position is not None else 0.0,
                duration,
                eof=True,
            )

        elif position is not None:
            positions.update(
                position,
                duration,
            )

        if position is not None:
            last_saved_position = position

        last_saved = time.monotonic()

    def end(eof: bool = False) -> None:
        nonlocal finished, ending_status, quit_requested

        if finished:
            return

        finished = True

        save(eof=eof)

        if report is not None:
            report.mark_ended("eof" if eof else "end")

        if eof:
            ending_status = 0

        if process.poll() is None and not quit_requested:
            quit_requested = True

            client.command("quit")

    try:
        while process.poll() is None:
            if observer is not None and begun:
                tick = CAPTION_TICK_SECONDS

            elif waiting:
                tick = SUBTITLES_POLL_SECONDS

            elif view is not None or live is not None:
                tick = LIVE_TICK_SECONDS

            else:
                tick = EVENT_TICK_SECONDS

            events = client.poll(tick)

            now = time.monotonic()

            for event in events:
                if event.name == "client-message":
                    if (
                        event.args[:1] == (CACHE_MESSAGE,)
                        and key.press()
                        and observer is not None
                    ):
                        observer.invalidate()

                    continue

                if event.name == "property-change":
                    name = event.property

                    seen.add(name)

                    value = event.data

                    if name == "time-pos":
                        if value is not None:
                            position = float(value)

                            if (
                                report is not None
                                and report.playback_at is None
                                and position > 0
                            ):
                                report.mark_playback()

                            if (
                                adaptive
                                and buffering
                                and buffered_since is None
                                and not finished
                                and position > 0
                            ):
                                buffered_since = now

                            if checkpoint_due and not finished:
                                save()
                                checkpoint_due = False

                    elif name == "duration":
                        duration = float(value) if value is not None else None

                    elif name == "eof-reached":
                        if bool(value):
                            end(eof=True)

                    elif name == "pause":
                        was_paused = paused
                        paused = bool(value)

                        if paused and not was_paused and not finished:
                            save()

                        if not paused:
                            last_saved = now

                    elif name == "paused-for-cache":
                        buffering = bool(value)

                        if report is not None:
                            report.buffering(
                                buffering,
                                now,
                            )

                        if not buffering:
                            buffered_since = None

                        elif adaptive and position is not None and position > 0:
                            buffered_since = now

                    elif name == "demuxer-cache-time":
                        edge = float(value) if value is not None else None

                    elif name == "mute":
                        muted = bool(value)

                    continue

                if event.name == "file-loaded":
                    if report is not None:
                        report.mark_loaded()

                    continue

                if event.name == "playback-restart":
                    if report is not None:
                        report.mark_playback()

                    continue

                if event.name == "seek":
                    checkpoint_due = True
                    buffered_since = None

                    continue

                if event.name == "end-file":
                    if event.reason == "eof":
                        end(eof=True)

                    elif event.reason == "error" and not finished:
                        message = event.error or "mpv could not play that stream"

                        if report is not None:
                            report.error = message

                        finished = True

                        save()

                        if report is not None:
                            report.mark_ended(f"error: {message}")

                        ending_status = LOAD_ERROR if transient_failure(message) else 1

                        if process.poll() is None and not quit_requested:
                            quit_requested = True

                            client.command("quit")

                    elif report is not None:
                        report.mark_ended(event.reason or "stop")

                    continue

            if ending_status is not None:
                break

            if (
                adaptive
                and buffering
                and position is not None
                and position > 0
                and not finished
                and buffered_since is not None
                and now - buffered_since >= ADAPTIVE_STALL_SECONDS
            ):
                save()
                finished = True

                if report is not None:
                    report.mark_ended("buffering")

                ending_status = ADAPTIVE_DOWNGRADE

                if process.poll() is None and not quit_requested:
                    quit_requested = True

                    client.command("quit")

                break

            if waiting and subtitles is not None and subtitles.done_yet():
                if observer is not None:
                    failure = subtitles.failure_message()

                    if failure is not None:
                        print(failure, flush=True)

                        observer.invalidate()

                    settled = subtitles.value()

                    if isinstance(settled, GrowingCaptions):
                        live = settled

                        live.start()

                    observer.begin(settled)

                    begun = True
                    waiting = False
                    reported_failure = False

                else:
                    live_captions = settled_live(subtitles)

                    if live_captions is not None:
                        waiting = False
                        view = LiveView(
                            client,
                            live_captions,
                        )

                    else:
                        waiting = not attach_subtitles(
                            client,
                            subtitles,
                        )

            if live is not None and observer is not None:
                seen_edge = edge if edge is not None else position

                if seen_edge is not None:
                    live.sample(
                        now,
                        float(seen_edge),
                    )

                notes = live.take_notes()

                if notes:
                    for note in notes:
                        print(note, flush=True)

                    observer.invalidate()

                if not reported_failure:
                    failure = live.failure_message()

                    if failure is not None:
                        reported_failure = True

                        print(failure, flush=True)

                        observer.invalidate()

            elif view is not None:
                view.pass_over(
                    position=position if "time-pos" in seen else _UNSET,
                    edge=edge if "demuxer-cache-time" in seen else _UNSET,
                )

            if (
                checkpoint_due
                and positions is not None
                and not finished
                and position is not None
            ):
                save()
                checkpoint_due = False

            if (
                positions is not None
                and not finished
                and position is not None
                and not paused
                and not buffering
                and now - last_saved >= SAVE_SECONDS
                and position != last_saved_position
            ):
                save()

            for line in key.drain_notes():
                say(line)

                if observer is not None:
                    observer.invalidate()

            if observer is not None and begun and position is not None:
                observer.render(
                    position,
                    duration,
                    muted,
                )

        if ending_status is not None:
            return ending_status

        if process.returncode is not None:
            return process.returncode

        return process.wait()

    finally:
        if report is not None:
            if report.buffering_since is not None:
                report.buffering(False)

            report.ended_at = time.monotonic()

        if positions is not None and position is not None and not finished:
            positions.update(
                position,
                duration,
            )

        if observer is not None and begun:
            observer.close()

        client.close()


def stream_arguments(
    streams: Streams,
) -> list[str]:
    """
    What mpv needs to play streams we resolved ourselves instead of being
    handed the page URL and extracting them for itself: the URLs are not a
    page, so yt-dlp is switched off.

    The picture and the sound arrive separately on most sources, so the
    second URL is mpv's external audio track.

    The headers a resolve reported are deliberately left out. Sending them
    is what made YouTube answer `HTTP error 400 Bad Request` on the stream
    URL, every time, where the same URL plays when mpv asks for it with its
    own headers - so the fewer of ours on the request, the better.
    """

    arguments = ["--ytdl=no"]

    if streams.video is not None and streams.audio is not None:
        arguments.append(f"--audio-file={streams.audio}")

    return arguments


def streams_message(
    url: str,
    streams: Streams | None,
    stream: bool,
) -> str:
    """
    What mpv was given to play, and so what it has to extract for itself:
    URLs a resolve found and kept, a page URL it extracts from, the stream
    URL a resolve just found, or - for a captioned item - the audio that
    was transcribed, which is the only audio the captions are in pace with.
    """

    if streams is not None:
        return "    Streams: resolved by subcast"

    if stream:
        return "    Streams: mpv extracts them from the page"

    if url.startswith(("http://", "https://")):
        return "    Streams: the stream URL subcast resolved"

    return "    Streams: the audio the captions were timed against"


def chosen_format(
    mode: str,
    url: str,
    stream: bool,
    streams: Streams | None,
    quality: int,
    live: bool,
) -> str:
    """
    What the run asked mpv to play, recorded in the playback report.
    """

    if streams is not None:
        return "streams resolved by subcast"

    if mode == WINDOW:
        return QualityPolicy(quality).window_format()

    if stream:
        return QualityPolicy(quality).audio_format(live)

    return "stream URL" if is_network(url) else "local file"


def playback_arguments(
    mode: str,
    *,
    mpv: str,
    url: str,
    subtitle_path: Path | None,
    chapters_path: Path | None,
    quality: int,
    stream: bool,
    streams: Streams | None,
    live: bool,
    reloading: bool,
    title: str | None,
    osc: str,
    subtitles: PendingSubtitles | None,
) -> list[str]:
    """
    The one mpv command line every playback surface is built from.

    The differences between the surfaces are listed here and nowhere
    else: whether a window is drawn, how captions are printed, and whether
    a terminal block owns the screen. The options every surface needs -
    buffer bounds, title, format selection, credentials, chapters and the
    target - are shared.
    """

    policy = QualityPolicy(quality)

    arguments = [mpv]

    if mode == WINDOW:
        arguments.extend(
            [
                "--force-window=yes",
                # Appended rather than set, so settings a user keeps for
                # other scripts survive.
                (
                    f"--script-opts-add=osc-visibility={osc},"
                    f"osc-scalewindowed={OSC_SCALE},"
                    f"osc-scalefullscreen={OSC_SCALE}"
                ),
                # mpv renders these captions itself, over the picture.
                f"--sub-font-size={SUB_FONT_SIZE}",
            ]
        )

    else:
        arguments.extend(
            [
                "--no-video",
                "--force-window=no",
            ]
        )

        if mode == CAPTION_BAR:
            # The block is ours. mpv prints subtitle text in the terminal
            # whatever --term-osd says, and would also auto-load the .srt
            # sitting next to the episode, so both have to be turned off.
            arguments.extend(
                [
                    "--sub-auto=no",
                    "--term-osd=no",
                    "--term-status-msg=",
                    # Informational output would scroll the screen and
                    # move the rows the block is pinned to; warnings and
                    # errors still show.
                    "--msg-level=all=warn",
                ]
            )

    if mode != CAPTION_BAR and (live or reloading):
        # mpv answers every subtitle reload by logging its whole track
        # list - four lines of terminal, every chunk of a broadcast - so
        # playback's own logging is turned down for a run whose captions
        # grow. Only that module: turning every module down takes the
        # terminal's subtitles with it.
        arguments.append("--msg-level=cplayer=warn")

    profile = buffer_profile(
        mode,
        url,
        live=live,
        network=(streams is not None or is_network(url)),
    )

    arguments.extend(profile.arguments())

    if title is not None:
        # What mpv would otherwise call the item is the URL it was
        # handed, which for a resolved stream is a signed link.
        arguments.append(f"--force-media-title={title}")

    if streams is None:
        if mode == WINDOW:
            arguments.append(f"--ytdl-format={policy.window_format()}")

        if stream:
            arguments.append("--ytdl=yes")

            if mode != WINDOW:
                arguments.append(
                    f"--ytdl-format={policy.audio_format(live)}",
                )

            arguments.extend(ytdlp.mpv_arguments())

        target = str(url)

    else:
        arguments.extend(stream_arguments(streams))

        target = streams.first

    if mode == WINDOW:
        if subtitle_path is not None:
            arguments.extend(
                [
                    f"--sub-file={subtitle_path}",
                    "--sid=1",
                ]
            )

        elif subtitles is not None:
            # Ours are on the way, so nothing else should take the screen
            # in the meantime: the file is added with `sub-add` when it
            # lands.
            arguments.append("--sid=no")

    elif mode == TERMINAL_AUDIO:
        if subtitle_path is not None:
            arguments.append(f"--sub-file={subtitle_path}")

        if subtitle_path is not None or subtitles is not None:
            arguments.extend(
                [
                    # Print the subtitles in the terminal, and keep the
                    # status line quiet so it does not redraw them. This
                    # is set either way: a file added later is printed the
                    # same.
                    "--term-osd=force",
                    "--term-status-msg=",
                ]
            )

    if chapters_path is not None:
        arguments.append(f"--chapters-file={chapters_path}")

    arguments.append(target)

    return arguments


def play_with_mpv(
    url: str,
    subtitle_path: Path | None = None,
    chapters_path: Path | None = None,
    stream: bool = False,
    positions: Positions | None = None,
    subtitles: PendingSubtitles | None = None,
    streams: Streams | None = None,
    live: bool = False,
    reloading: bool = False,
    title: str | None = None,
    cache: CacheWork | None = None,
    report: PlaybackReport | None = None,
) -> int:
    """
    Play audio through mpv's own terminal output.

    `streams` are the URLs our own resolve found, which save mpv the same
    extraction. A stream mpv cannot load - sites turn one down now and then -
    falls back to the page URL, which mpv extracts for itself, so a refusal
    costs a retry rather than the run.

    `live` is a broadcast: its formats are muxed, so the sound is what the
    cheapest one carries.

    `reloading` is any item whose captions arrive while it plays - a
    broadcast's, or a file being heard: mpv answers every reload by logging
    its whole track list - four lines of terminal between the captions -
    so playback's own informational logging is turned down for one. Only
    that module: turning every module down (`all=warn`) takes the
    terminal's subtitles with it, and warnings and errors show either way.

    `title` names the item to mpv. Nothing a run draws itself shows it -
    the captions are ours and the status line is off - so it is there for
    the surfaces mpv has that we do not: the OSD, and the window title a
    user's own settings build from `media-title`.

    `cache` is what the key that caches the item asks for (`CacheKey`).
    """

    mpv = mpv_path()

    print()
    print("Starting mpv...")
    print(f"    {url}")

    print(
        streams_message(
            url,
            streams,
            stream,
        )
    )

    if subtitle_path is not None:
        print(f"    {subtitle_path}")

    print()

    def command_for(
        streams: Streams | None,
    ) -> list[str]:

        return playback_arguments(
            TERMINAL_AUDIO,
            mpv=mpv,
            url=str(url),
            subtitle_path=subtitle_path,
            chapters_path=chapters_path,
            quality=1080,
            stream=stream,
            streams=streams,
            live=live,
            reloading=reloading,
            title=title,
            osc=OSC_VISIBILITY,
            subtitles=subtitles,
        )

    def rebuild() -> list[str]:
        # The second attempt drops our streams: mpv extracts the page for
        # itself, which is the path that always works.

        return command_for(None)

    if report is not None:
        report.profile = buffer_profile(
            TERMINAL_AUDIO,
            url,
            live=live,
            network=(streams is not None or is_network(url)),
        ).name
        report.format = chosen_format(
            TERMINAL_AUDIO,
            url,
            stream,
            streams,
            1080,
            live,
        )

    return run_mpv(
        command_for(streams),
        positions,
        subtitles,
        rebuild=(rebuild if streams is not None else None),
        cache=cache,
        report=report,
    )


def play_window(
    url: str,
    subtitle_path: Path | None = None,
    chapters_path: Path | None = None,
    quality: int = 1080,
    stream: bool = False,
    positions: Positions | None = None,
    subtitles: PendingSubtitles | None = None,
    streams: Streams | None = None,
    live: bool = False,
    reloading: bool = False,
    title: str | None = None,
    osc: str = OSC_VISIBILITY,
    cache: CacheWork | None = None,
    report: PlaybackReport | None = None,
    streams_at: Callable[[int], Streams | None] | None = None,
) -> int:
    """
    Play video in an mpv window, with the subtitles we produced.

    Terminal captions only make sense for audio: with video, mpv renders
    them itself, over the picture, and asks for `SUB_FONT_SIZE` rather than
    mpv's own smaller default. `osc` is what mpv's on-screen controller
    does - the title bar of a window a compositor does not decorate, which
    draws the item's name that `title` forces onto `media-title` - and it is
    drawn at `OSC_SCALE`.

    `streams` are the URLs our own resolve found, which save mpv the same
    extraction. A stream mpv cannot load - sites turn one down now and then -
    falls back to the page URL, which mpv extracts for itself, so a refusal
    costs a retry rather than the run.

    `live` is a broadcast, whose captions are reloaded as they are made:
    mpv answers every reload by logging its whole track list, so playback's
    own informational logging is turned down for one. Only that module:
    turning every module down (`all=warn`) takes the terminal's subtitles
    with it, and warnings and errors show either way.

    `title` names the item in the window instead of the URL mpv was handed
    - a signed stream link, or a page - which is what the title bar would
    otherwise show. It is forced onto `media-title`, so the title the
    user's own `--title` builds from that property is what is drawn.

    `cache` is what the key that caches the item asks for (`CacheKey`),
    bound to mpv's own keyboard so it works while the window has it.

    A network video that stays stalled after playback has started steps
    down one rung of the quality ladder and restarts at the same position;
    `streams_at` asks for the lower streams, when the caller can resolve
    them. A broadcast and a local file are left alone.
    """

    mpv = mpv_path()

    print()
    print("Starting mpv...")
    print(f"    {url}")

    print(
        streams_message(
            url,
            streams,
            stream,
        )
    )

    if subtitle_path is not None:
        print(f"    {subtitle_path}")

    print()

    def command_for(
        streams: Streams | None,
        cap: int,
    ) -> list[str]:

        return playback_arguments(
            WINDOW,
            mpv=mpv,
            url=str(url),
            subtitle_path=subtitle_path,
            chapters_path=chapters_path,
            quality=cap,
            stream=stream,
            streams=streams,
            live=live,
            reloading=reloading,
            title=title,
            osc=osc,
            subtitles=subtitles,
        )

    def plan_downgrade(
        current_streams: Streams | None,
        cap: int,
    ) -> tuple[int, Streams | None] | None:
        lower = lower_quality(cap)

        if live or lower is None:
            return None

        target = current_streams.first if current_streams is not None else str(url)

        if not is_network(target):
            return None

        if current_streams is None:
            return (lower, None) if stream else None

        if streams_at is None:
            return None

        try:
            lower_streams = streams_at(lower)

        except Exception:
            lower_streams = None

        if lower_streams is None and not stream:
            return None

        return lower, lower_streams

    if report is not None:
        report.profile = buffer_profile(
            WINDOW,
            url,
            live=live,
            network=(streams is not None or is_network(url)),
        ).name

    current = quality
    current_streams = streams

    while True:
        plan = plan_downgrade(current_streams, current)

        if report is not None:
            report.format = chosen_format(
                WINDOW,
                url,
                stream,
                current_streams,
                current,
                live,
            )

        def rebuild(cap=current) -> list[str]:
            # The second attempt drops our streams: mpv extracts the page
            # for itself, which is the path that always works.

            return command_for(None, cap)

        status = run_mpv(
            command_for(current_streams, current),
            positions,
            subtitles,
            rebuild=(rebuild if current_streams is not None else None),
            cache=cache,
            report=report,
            adaptive=plan is not None,
        )

        if status != ADAPTIVE_DOWNGRADE or plan is None:
            return status

        lower, lower_streams = plan

        print(
            f"    Playback stalled; lowering quality to {lower}p.",
            flush=True,
        )

        current = lower
        current_streams = lower_streams
