# subcast

![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

Play or save an episode or video with subtitles.

Subcast uses the captions a site already publishes. When a site publishes none,
it transcribes the audio on your own machine with Whisper. A segment title sits
above the captions, and you can jump between segments while you watch.

Sources:

- **YouTube** — videos, playlists, channels and live broadcasts. Subcast uses
  YouTube's own captions and chapters.
- **BBC Audio** — a programme, a series, a category of programmes, or a
  station's schedule. Subcast reads what the page carries, and plays the
  version BBC syndicates.
- **Bloomberg podcasts** — a series page, read through the feed the show is
  published as.
- **Acast shows** — Acast's page for a show, or a publisher's page whose
  episodes it publishes, such as an Irish Times podcast. Subcast reads the feed
  the show is published as.
- **Apple Podcasts** — a show, or one episode of it. Subcast reads the feed the
  page says the show is published as, which is the URL a podcast client is
  served.
- **Podcast feeds** — any RSS feed whose items enclose audio, played from that
  audio.
- **RTÉ Radio 1** — any programme page. Subcast reads the segment list RTÉ
  publishes, and transcribes the audio where the programme has no captions.

A live broadcast has no finished audio and usually no captions, so `--subs`
transcribes it while it airs. Its captions follow the picture by a few seconds.

## Requirements

- Python 3.11 or newer.
- `mpv` to play. `ffmpeg` or `ffprobe` to read a stream's length.
- `yt-dlp` for YouTube. The `youtube` extra installs it.
- Chromium for Playwright, which only the RTÉ source needs.
- `faster-whisper` for transcription. The `subs` extra installs it.

## Install

Install subcast with `uv` or `pipx`. Both keep it in an isolated environment on
`PATH`:

```bash
uv tool install ".[subs,youtube]"
uvx --from ".[subs,youtube]" playwright install chromium

pipx install ".[subs,youtube]"
pipx run --spec ".[subs,youtube]" playwright install chromium
```

Install Chromium with the same tool that runs subcast. Playwright keys its
browser cache by revision, so a browser installed by another environment is not
found.

To install from the repository instead of a checkout, replace
`".[subs,youtube]"` with
`"subcast[subs,youtube] @ git+https://github.com/Aegeaner/subcast"`.

To work on the code, install from a checkout:

```bash
git clone https://github.com/Aegeaner/subcast
cd subcast
python -m venv .venv && . .venv/bin/activate
pip install -e ".[subs,youtube,dev]"
playwright install chromium
```

## Get started

**Play a YouTube video.** Give subcast any video, playlist or channel URL:

```bash
subcast https://youtu.be/<id>
```

An mpv window opens. Captions the video publishes arrive on their own, usually
within seconds and without using the GPU. The window names the item it plays
rather than the URL it was fetched from, and keeps naming it for as long as it
plays. Playback keeps a bounded read-ahead buffer, saves your place as you seek
or pause, and ends the session when the item finishes. If a network video
stalls, it steps down to a lower height and resumes where it was; broadcasts
and local files are left alone.

Subcast reads YouTube cookies from Brave by default, so a browser signed in to
YouTube is used before YouTube asks you to sign in to confirm you are not a
bot. Name another browser or a cookie file when you need to:

```bash
subcast https://youtu.be/<id> --cookies-from-browser firefox
subcast https://youtu.be/<id> --cookies ~/youtube-cookies.txt
```

**Open the command shell.** Run subcast with no arguments and it opens the
command shell. `/list` prints your saved feeds with the source each is read by,
`/feed` opens one, `/add` keeps a feed, `/remove` forgets one, `/cached` lists
the episodes you kept with `d` that are still inside their lifetime and
plays the one you choose, `/tasks` shows how many caching tasks are running or
queued and their progress, `/help` explains a command, and `/quit` leaves.
Each command is the options it means, so `/feed c4` is `subcast --feed c4
--pick --subs` and `/cached` is `subcast --cached`. `/feed` with no name opens
`morning`, the newest RTÉ Morning Ireland, and `/feed bbcnews` or `/feed 3`
opens a saved feed by name or number. TAB completes a feed's name after
`/feed`, one word at a time.

Opening a feed shows its key-driven episode list. Move with the arrows or
`j`/`k`; Enter plays the highlighted episode, Space picks several, `d` marks
one for caching with its subtitles, `r` refreshes the listing, and `q` returns
to the prompt. When playback ends, the same feed's episode list comes back for
another pick.

Ctrl-C steps back one level: while an episode plays it stops playback and
returns to that feed's episodes list; at the list it returns to the prompt and
prints the saved feeds. `/quit` and Ctrl-D leave the shell. The same commands
work in a pipe:

```
printf '/list\n/feed c4\n/quit\n' | subcast
```

**Play an episode that has no captions.** A flag with no URL opens the feed
called `morning`, which is the newest RTÉ Morning Ireland, and `--subs`
transcribes it:

```bash
subcast --subs
```

The episode plays in the terminal, with captions drawn by subcast:

```
[1/3] Finding items (rte):
    Morning Ireland: https://www.rte.ie/radio/radio1/morning-ireland/
    1 item(s)

[2/3] Preparing:
    Published segments: 17
    Loading Whisper model small.en (cuda/float16)...
    Transcribed: 121 min / 121 min (100%)

[3/3] Playing:

▌ 8am News Bulletin
Good morning again, this is Morning Ireland with Gavin Jennings
and Sarah McInerney. We're here with you until nine...
```

Playback starts straight away, and the captions arrive while it plays: the
model hears the audio as it streams, a span at a time, and mpv reads the caption
file again each time it grows. Nothing waits for a download or for the whole
transcription. An item its site will not serve in spans is downloaded first,
because those captions have to belong to the copy that plays. The transcript is
cached once the whole item has been heard, so later runs reuse it, and an item's
cache is dropped once nothing has used it for a week, so the cache does not grow
without end.

**Play another RTÉ Radio 1 programme.** A programme page is a listing, so you
can pass it the way you pass a channel URL:

```bash
subcast https://www.rte.ie/radio/radio1/this-week/
```

`--pick` chooses from the episodes the page lists, and `--add-feed` saves the
programme under its own name.

**Play a podcast.** Pass a feed, a Bloomberg series page, a BBC Audio page, an
Acast show page, a publisher's podcast page, or an Apple Podcasts show or
episode:

```bash
subcast https://www.bloomberg.com/podcasts/series/bloomberg-news-now
subcast https://www.bbc.com/audio/brand/p002vsmz --subs
subcast https://www.irishtimes.com/podcasts/in-the-news/
subcast https://podcasts.apple.com/us/podcast/huberman-lab/id1545953110
```

A feed states the audio and its length, so a podcast plays from the file its
publisher serves. Its captions are heard from that audio, the way they are for
an RTÉ programme.

**Keep a listing to come back to.** A channel, a programme or a podcast feed
saves under a name you choose:

```bash
subcast https://www.rte.ie/radio/radio1/this-week/ --add-feed --name this-week
subcast --feed this-week
```

`--feeds` lists what you saved and the source each one is read by, so a list
that mixes a channel with a radio programme says which pipeline each goes
through.

**Choose from a long listing.** A channel or playlist holds more than one item,
so ask for the listing and pick from it:

```bash
subcast "https://www.youtube.com/@channel/videos" --pick
```

On a terminal, the episode list is the Rich key-driven menu: Enter plays the
highlighted entry, Space selects entries for playback, and `d` marks entries
for download into the cache with their subtitles. A selection can mix both, and
what you play plays while marked entries are kept beside it. When standard
input is not a terminal, type a selection such as `3`, `2,5-7`, `2d,1` or
`all`; Enter stops without playing anything.

**Keep a copy.** Download an item and its subtitles instead of watching:

```bash
subcast <url> --save --subs
```

Subcast prints the path it wrote, under `~/Videos/<source>/`.

**Keep what is playing.** Press `d` while an item plays to put that item in the
cache with its subtitles, without stopping the playback. Subcast says
`Cached: <path>` and `Subtitles ready: <path>`, each as it lands. Items are kept
one at a time, in the order they were asked for. In the shell, a marked choice
from an episode list returns to that list at once while the item is cached in
the background, the menu shows the latest cache progress, and entries already in
the cache are marked `✓`. Any work still going when you leave the command
finishes in the background.

**Play a cached episode.** Run `/cached` in the shell, or `subcast --cached`.
The list holds the items you kept with `d`, not items that were only cached
while they played. It comes from local cache files, without a network request,
and names each cached episode's show, publish date and title when the cache
knows them.
It marks the ones already played or left partway, and plays the episode you
choose with the arrow keys from its cached audio and subtitles, resuming where
you left it.
Press `d` on a played episode to remove it from this list; its cached audio
and subtitles stay, so `/feed` still marks it cached and the cache lifetime
still decides when the files go.

## Documentation

| Guide | Contents |
| --- | --- |
| [How-to guides](https://github.com/Aegeaner/subcast/blob/main/docs/how-to.md) | Recipes for listings, feeds, saving, captions and problems. |
| [Reference](https://github.com/Aegeaner/subcast/blob/main/docs/reference.md) | Options, files, environment variables and exit codes. |
| [Explanation](https://github.com/Aegeaner/subcast/blob/main/docs/explanation.md) | How the pipeline, streams, segments and captions work. |
| [Contributing](https://github.com/Aegeaner/subcast/blob/main/CONTRIBUTING.md) | Tests, lint, and the shape of a good change. |

## Licence and privacy

Captions are generated on your machine. Nothing is uploaded and no analytics
are collected.

Subcast is not affiliated with RTÉ, YouTube, the BBC, Bloomberg, Acast, Apple or
The Irish Times, and is not endorsed by any of them. Licence:
[MIT](https://github.com/Aegeaner/subcast/blob/main/LICENSE).
