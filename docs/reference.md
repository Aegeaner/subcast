# Reference

Options, variables, paths, keys and exit statuses.

For the tasks these support, see the [how-to guides](how-to.md). For the
reasoning behind them, see the [explanation](explanation.md).

## Command syntax

```
subcast [url] [options]
```

`url` is a YouTube video, playlist or channel, a BBC Audio page or schedule, a
Bloomberg podcast series, an Acast show page or a publisher's page it serves, a
podcast feed, or an RTÉ Radio 1 programme or episode. If you omit it, subcast
opens the feed called `morning`, which is the latest episode of RTÉ Morning
Ireland. A machine whose feeds file has never been written is given that feed
the first time a run needs one.

Run subcast with no arguments and it opens the command shell, which reads
commands from standard input until `/quit` or the end of it, on a terminal and
in a pipe alike. The prompt opens with `/help` printed, and every command stays
in the terminal's scrollback.

| Command | Effect |
| --- | --- |
| `/list` | The saved feeds with the source each is read by: `--feeds`. |
| `/feed [<name or number>]` | Open a feed and choose what to play: `--feed <name> --pick --subs`. With no name, `morning`, the feed a run with no URL opens. |
| `/cached` | List the items you kept with `d` from every source still inside their cache lifetime, with their show, publish date, title and play state, and choose one with the arrow keys: `--cached`. Items only cached while they played are not listed. The list is read from local cache files and makes no network request; an older cache is named through its kept listing. Press `d` on a played episode to hide it from this list; its cached files stay until the cache lifetime drops them. |
| `/tasks` | Show the caching queue: how many tasks are running or queued, the active caching worker thread, and the running task's latest progress. On a terminal the screen updates live until `q` or Escape; in a pipe it prints one snapshot. The queue runs one task at a time, and the item being played is not part of it. |
| `/add <alias> <url>` | Keep a feed under an alias: `--add-feed --name <alias> <url>`. A name that already means another URL is refused. |
| `/remove <alias>` | Forget a feed: `--remove-feed <alias>`. |
| `/help [<command>]` | Print the commands, or one of them with the command line it is the same as. |
| `/quit` | Stop the shell. Ctrl-D and a signal do the same. |

A command is the arguments it means, so everything in this reference applies:
`/feed c4` is `subcast --feed c4 --pick --subs`. The name a feed is asked for by
is a name rather than a URL - `/feed` given a URL looks it up as a name and
finds none - and `/add` is the one command a URL is given to, where it is kept
rather than played. TAB completes that name: `/feed mor` finishes into
`/feed morning`, a name of several words is completed one word at a time, and
the names completed from are the feeds file as it stands when TAB is pressed, so
a feed `/add`ed or `/remove`d in the session is completed the next time. Nothing
else on the line is completed. What a command does not do is
end the shell: a URL that does not work, a feed that does not answer and an
interrupted playback all report themselves and the prompt returns. A command
that fails prints its `Error:` line and the shell reads the next command.
Playback that reaches its end returns to the same feed's episode list, and on a
terminal Ctrl-C steps back one level: from an episode to that list, and from
that list to the prompt with the saved feeds printed. `/quit`, Ctrl-D, `SIGTERM`
and `SIGHUP` stop the shell. Every argument on the command line is a run, so
`subcast --subs` plays the feed a run with no URL opens rather than opening the
shell.

## Options

| Option | Effect |
| --- | --- |
| `<url>` | The item, listing or programme to work on. Omitted: subcast opens the feed called `morning`. |
| `--list` | Print the listing and stop. |
| `--limit N` | How many entries to play, newest first. Default `1`; `0` plays all. A menu shows the newest `SUBSCAST_LIMIT` (30 by default) unless `N` says otherwise. |
| `--pick` | Open the episode list and choose from it. On a terminal this is the key-driven Rich menu; with non-terminal input it reads a line selection. A marked entry downloads into the cache with its subtitles instead of playing. |
| `--no-pick` | Play the newest entry without asking. |
| `--search QUERY` | Search YouTube instead of taking a URL. |
| `--feed NAME` | Open a saved feed, by name or by its number in `--feeds`. With no URL, the feed called `morning` is the one opened. |
| `--feeds` | List the saved feeds with the source each is read by, then stop. |
| `--cached` | List the items you kept with `d` from every source whose cache lifetime has not expired, with their show, publish date, title and play state, and choose one with the arrow keys. Items only cached while they played are not listed. The list is read from local cache files and makes no network request. The episode plays from the cache under the same key, so its saved position resumes, and an episode played to the end is marked played. Press `d` on an episode played to the end or left partway to hide it from this list; its cached files stay until the cache lifetime drops them, and an unplayed episode is kept. |
| `--add-feed` | Save the URL as a feed: a YouTube playlist or channel, an RTÉ programme, a BBC Audio programme, category or schedule, a Bloomberg podcast series, an Acast show page or a publisher's page it serves, or any podcast feed. Named by `--name`, or after the listing. A name that already means another URL is refused. |
| `--name NAME` | The name `--add-feed` saves the feed under, which is the alias `--feed` asks for it by. |
| `--remove-feed NAME` | Forget the feed called `NAME`. |
| `--save` | Download into `~/Videos/<source>/` instead of streaming, then stop. |
| `--no-play` | Prepare everything and start no player. |
| `--audio-only` | Play the audio with terminal captions instead of video in a window. |
| `--quality HEIGHT` | Maximum video height for streaming and `--save`. Default `1080`. A network video that stalls steps down to the next lower height and resumes at the same position. |
| `--cookies-from-browser BROWSER` | Read YouTube cookies from this browser, with an optional profile after a colon, as yt-dlp does. Default `brave`. Every yt-dlp run and mpv's yt-dlp use the same cookies. Mutually exclusive with `--cookies`. |
| `--cookies FILE` | Read YouTube cookies from a Netscape-format cookie file instead of a browser. Mutually exclusive with `--cookies-from-browser`. |
| `--osc {always,auto,never}` | What mpv's on-screen controller does while a video plays: kept on screen (default), shown when the mouse moves, or never drawn. It is the title bar of a window the compositor does not decorate, and it names the item. |
| `--subs`, `--subtitles` | Transcribe the item locally where the source publishes no captions. The captions are heard from the audio the item plays - the stream itself, by range, when the site serves the same bytes to every request, and a copy downloaded first otherwise - and are written as they are heard: they appear while the item plays and keep ahead of it. A broadcast is heard from the pieces the playlist the player reads names, one at a time. On a live broadcast this is the only way it gets captions at all. |
| `--subs-from {auto,published,asr}` | Where subtitles come from. Default `auto`. On a broadcast, `published` leaves it with none, because its captions have to be made. |
| `--whisper-model MODEL` | The faster-whisper model used for transcription. Default `small.en`. |
| `--whisper-device {auto,cuda,cpu}` | Device for transcription. Default `auto`. |
| `--subs-scale {auto,1,2,3}` | Caption size for the terminal block. Default `auto`. |
| `--subs-style {auto,bar,osd}` | `bar` draws the terminal block, `osd` lets mpv print captions, `auto` decides. Default `auto`. |
| `--no-resume` | Start from the beginning. The position is still remembered as it plays. |
| `-h`, `--help` | Print the options and stop. |

## Environment variables

| Variable | Effect |
| --- | --- |
| `SUBSCAST_LIMIT` | Entries a menu shows. Default `30`. `--limit` overrides it for one run. A value that is not a number leaves the default in place. |
| `SUBSCAST_COOKIES_FROM_BROWSER` | Browser to read YouTube cookies from, as in `--cookies-from-browser`. Default `brave` when the command line names no cookies. |
| `SUBSCAST_COOKIES` | Netscape-format cookie file to read YouTube cookies from, as in `--cookies`. Used when `SUBSCAST_COOKIES_FROM_BROWSER` is unset and the command line names no cookies. |
| `XDG_CACHE_HOME` | Cache root. Default `~/.cache`. The cache goes in `<root>/subcast/<source>/`. |
| `XDG_CONFIG_HOME` | Config root. Default `~/.config`. Saved feeds live in `<root>/subcast/feeds.json`. |

## Files and directories

| Item | Path |
| --- | --- |
| `--save` output | `~/Videos/<source>/<title>.mp3` (RTÉ, BBC, Bloomberg, Acast and podcasts) or `.mp4` (YouTube) |
| Subtitles | `$XDG_CACHE_HOME/subcast/<source>/<id>.srt`, `<id>.chapters.txt` |
| Broadcast captions | `$XDG_CACHE_HOME/subcast/<source>/<id>.live.srt`, written as the broadcast airs |
| Cache | `$XDG_CACHE_HOME/subcast/<source>/<id>.mp3`, `.mp4`, `.cues.json`, `.segments.json`, `.meta.json` (title, length, podcast, publish date, stream URLs) |
| Listings | `$XDG_CACHE_HOME/subcast/<source>/listings/<url hash>.json` |
| Playback position | `$XDG_CACHE_HOME/subcast/<source>/<id>.position` |
| Feeds | `$XDG_CONFIG_HOME/subcast/feeds.json` |

The cache is keyed by the item's own id: an episode UUID for RTÉ, a video id for
YouTube, an episode id for BBC, and a clip id for a podcast, an Acast show or an
Apple Podcasts show.

## Cache lifetimes

| Item | Lifetime |
| --- | --- |
| `<id>.meta.json` (title, length, podcast, publish date, stream URLs) | 30 days, or until the title no longer matches |
| `listings/<hash>.json` | 7 days; a menu refreshes it in the background anyway |
| Signed stream URLs | reused until 10 minutes before they expire |
| `<id>.srt`, `<id>.segments.json`, `<id>.chapters.txt` | rendered from the transcript on every run |
| `<id>.live.srt` | written while a broadcast airs, and left behind afterwards |
| `<id>.kept` | marks an item kept with `d` for `/cached`; dropped with the item's other files |
| `<id>.hidden` | marks an item hidden from `/cached`; dropped with the item's other files |
| An item's cached files | dropped together by the next run once the newest of them is more than 7 days old |

A run sweeps the cache before it reads any of it, and drops an item whole: its
audio, the transcript heard from that audio, the subtitles, the segments, the
position and anything a killed download left behind. A transcript is in pace
with the audio it was heard from, so a run left holding one of them would have
captions nobody can vouch for.

An item's age is the age of its newest file. Resuming an episode, or rendering
its subtitles again, keeps the whole of it. A menu is not an item: `listings/`
is not swept, because a picker refreshes it from the source anyway.

## Sources

| Source | Behaviour |
| --- | --- |
| `acast` | A show published on Acast: Acast's own page for it (`shows.acast.com/<show>`), or a publisher's page whose episodes Acast serves, such as an Irish Times podcast. Acast's page links the feed the show is published as; a publisher's page names the show in the stream its own cards play from, and a page carrying more than one show is refused with the feeds it holds. Everything after that is a podcast feed. |
| `apple` | An Apple Podcasts show, or one episode of it. Subcast reads the feed the page says the show is published as, which is the URL a podcast client is served, so a show plays from the audio its publisher publishes. A link to one episode plays that episode rather than the newest one: the page names it by the guid the feed gives it, and a guid the feed does not carry is refused. A channel is refused, because a channel is a group of shows rather than one of them. Everything after the feed is a podcast feed. |
| `bbc` | A BBC Audio page: a programme, a series, a category, a station's schedule, or one episode. Subcast reads the payload the page is rendered from, so a listing costs one request; the version the audio is addressed by comes from the programme's own JSON when an item is played, and that is the version BBC publishes for download. A category lists programmes, an item that is a programme plays its newest episode, and a schedule lists the programmes a station puts out over a day. A programme page carries ten episodes at a time, and a deeper listing asks for the pages it needs. |
| `bloomberg` | A Bloomberg podcast series. Bloomberg's own pages refuse anything that is not a browser, so the show is read where it is hosted: its show page names the programme and links the feed it is syndicated as. Everything after that is a podcast feed. |
| `podcast` | Any RSS feed whose items enclose audio. The enclosure is the audio and `itunes:duration` its length, and a resolve has nothing left to find. A transcript a feed publishes is not read: it is timed against the file the publisher made, which is not always the file that arrives (`--subs` hears the audio that plays). |
| `rte` | Any RTÉ Radio 1 programme. Its page is a listing, and an episode URL is one item. Subcast reads the clip list and the programme's own schedule from the pages it fetches, and drives the RTÉ player in a headless browser for the stream URL, so an item of this source is never played from its page URL. Segment titles come from the clock times where the clip list carries them, and from the spoken words where it does not. A captioned episode plays the audio it was transcribed from, not a second fetch of the stream. |
| `youtube` | Videos, playlists and channels, listed with `yt-dlp --flat-playlist`. Chapters and caption tracks come from the player JSON. A broadcast is marked as one: it is played as it airs, and captioned by transcribing it while it plays. Every yt-dlp run carries the remote JavaScript challenge solver and Brave cookies unless another source is named. |

## Episode list keys

| Key | Effect |
| --- | --- |
| `↑`/`↓`, `j`/`k` | Move the highlight. `Home` and `End` jump to the ends. |
| `Enter` | Play the highlighted episode, or the selected set. |
| `Space` | Toggle the highlighted entry in the selected set. |
| `d` | Mark the highlighted episode for download into the cache with its subtitles. The list stays open and shows the latest cache message while the item is kept in the background; entries already in the cache are marked `✓`. |
| `r` | Refresh the listing. |
| `q`, `Escape` | Leave the episode list and return to the prompt. |
| `1`–`9` | Jump to that numbered entry. |
| `Ctrl-C` | Stop playback and go back one level: episode → that feed's episode list → prompt with the saved feeds. |

## Player keys

Keys go to mpv, so any binding in your `mpv.conf` works.

| Key | Effect |
| --- | --- |
| `q`, `Escape` | Stop playback gracefully and return to the same feed's episode list; a position mid-item is kept for resuming. |
| `m` | Mute or unmute. The terminal block marks a muted stream with `[muted]`. |
| `d` | Put the item being played into the cache, with its subtitles, without stopping the playback. The work goes into the run's queue and is done beside the playback, so the key does not wait for it: `Cached: <path>` and `Subtitles ready: <path>` are said as each half lands, and asking for the same item again says where it stands instead of queueing it twice. The binding is made over mpv's IPC as playback starts, so it works whether mpv's window or the terminal has the keyboard, and nothing of yours is written into an `input.conf`. It does nothing on a broadcast, which has no finished audio to keep. |
| `d` in the shell | The same, in the shell's queue. Work still going when a command ends finishes in the background, and its lines are said over the prompt as they land. |
| `PageUp`, `PageDown` | Jump to the previous or next published segment. |
| `Ctrl-C` | Stop what is running and clear the terminal block. In the shell it goes back one level: from an episode to the same feed's episodes list, and from that list to the prompt with the saved feeds. `/quit` leaves the shell. |

An item being kept prints no progress line, because a percentage replaces the
line before it: it belongs to a terminal that is watching one thing, and the
lines of an item being kept are said by whatever owns the screen - a prompt, or
a caption block. What is said is the file, the model load, the hearing and the
two lines above.

## Terminal support

| Feature | Requirement |
| --- | --- |
| Terminal caption block | `--subs-style=bar`, or `auto` with stdout on a terminal. |
| Scaled captions | A terminal that renders scaled text, such as kitty 0.40 or newer. Subcast asks the terminal and falls back to normal size elsewhere. |
| Block width | Follows the window, including resizes and maximises. |

## mpv options that affect subcast

Subcast passes the flags each mode needs and leaves the rest of your `mpv.conf`
alone, so a stock mpv works.

| Option | Effect on subcast |
| --- | --- |
| `keep-open`, `keep-open-pause` | Subcast ends the session at end of file and asks mpv to quit, so `keep-open=yes` does not leave the player paused at the credits; the position is dropped either way. |
| `save-position-on-quit`, `watch-later-*` | The player's own resume, on different keys from subcast's. Subcast passes `--start` at launch and writes its own position file on seeks, pauses and exit. |
| `cache`, `cache-pause`, `cache-pause-initial`, `cache-pause-wait` | Subcast sets a buffer profile for each playing surface and source, starting without waiting and resuming a stalled stream only after its hysteresis target is reached. |
| `cache-secs`, `demuxer-readahead-secs`, `demuxer-hysteresis-secs`, `demuxer-max-bytes`, `demuxer-max-back-bytes`, `network-timeout` | The bounds and stall behaviour of the buffer profile: shallower for a broadcast, deeper for a recording, smaller byte limits for sound. |
| `ytdl`, `ytdl-format` | Subcast sets both for anything it streams, so a global setting applies only to videos you play outside subcast. |
| `sub-auto`, `term-osd`, `term-status-msg` | Subcast sets these per run, so the terminal block owns the bottom rows. |
| `sub-font-size` | Subcast asks for its own size on a run with video, because mpv draws those captions and its default is small for them. A run without video draws captions in the terminal's font, where mpv's size means nothing. |
| `title` | Subcast forces the item's name onto `media-title`, which the window title is built from, so a window names the episode rather than the URL it plays. Your own `title` still formats it. |
| `osc-visibility`, `osc-scalewindowed`, `osc-scalefullscreen` (in `script-opts`) | Subcast sets these for a window. mpv's on-screen controller is the title bar of a window the compositor does not decorate and it draws the item's name, so `--osc` decides what it does and a run draws it bigger. `osd-font-size` is not what sizes it. Set with `--script-opts-add`, so settings you keep for other scripts survive. |
| `msg-level` | Subcast turns playback logging down to warnings for the player module while a broadcast plays, because every subtitle reload makes mpv log its whole track list. Other modules keep their level, and warnings and errors still show. |

## Exit statuses and messages

| Status or message | Meaning |
| --- | --- |
| `0` | The run finished. |
| `2` | The stream could not be played. Subcast retries once, handing mpv the page URL. |
| `4` | The player quit on a signal, such as `Ctrl-C`; a listing returns to its episodes list instead of reporting it. |
| `130` | The run was interrupted: `Ctrl-C` outside the shell, or a signal asking it to end. In the shell, `Ctrl-C` goes back a level and this status is not reached. |
| Any other status | Reported as `mpv exited with <status>`. |
| `Streams: resolved by subcast` | The player was given stream URLs from the cache. |
| `Streams: mpv extracts them from the page` | The player was given the page URL and resolves it itself. |
| `Streams: the stream URL subcast resolved` | The player was given the stream URL a resolve just found, for a source whose URL is a page it could not play. |
| `Streams: the audio the captions were timed against` | The player was given the audio this run transcribed, because a source that stitches ads in per request does not serve the same audio twice. |
| `Captions are heard from the stream while it plays.` | The captions are being heard from the same URL the player is reading, a span at a time. |
| `Fetching the audio to transcribe: <length>.` | The item is being downloaded before playback: its site will not serve it in spans, or no player is waiting for it. |
| `Using the cached transcript; not asking YouTube again.` | The cache satisfied the run. |
| `Fetching captions: <language>` | A published caption track is being downloaded. |
| `Published captions (<language>): <n> cues` | Published captions were used. |
| `Live broadcast: captions made as it plays` | The item is a broadcast, and this run transcribes it as it airs. |
| `Live captions failed: <reason>; playing without them.` | The broadcast's capture or transcription gave up. Playback carries on. |
| `Live captions: the broadcast's playlist was renewed.` | The URL the playlist was published under expired while the broadcast was still airing, and a fresh one was resolved. Said once. |
| `Live captions: a piece of the broadcast could not be fetched.` | One piece was lost, and the broadcast carries on without it. Said once. |
| `Live captions: a piece of the broadcast could not be decoded (<reason>).` | One piece was fetched but would not decode, and the broadcast carries on without it. Said once. |
| `Live captions cannot keep up with this broadcast; skipping ahead to the live edge.` | Transcription is slower than the broadcast, so the oldest waiting chunks are dropped. Said once. |
| `Live captions: <n> chunk(s) heard, <m> with no speech, <k> skipped.` | The end of a broadcast run: what its captions came to. |
| `Heard <n> min / <m> min (<p>%)` | How much of a file being transcribed has been heard. |
| `Captions heard to <n> min of <m> min; the rest is made next run.` | The item ended before the whole file had been heard, so nothing was cached. |
| `Captions failed: <reason>; playing without them.` | The transcription gave up. Playback carries on. |
| `A live broadcast cannot be saved while it airs; wait for the video of it.` | `--save` on a broadcast, which has no end to download up to. |
| `Caching: <title>` | An ask - a `d` choice, or the `d` key - and the item is in the run's queue. |
| `Cached: <path>` | The item's audio is in the cache. A later run plays that copy. |
| `Subtitles ready: <path>` | The transcript is made and its subtitles are written. |
| `Still keeping an item in the cache; Ctrl-C leaves without it.` | The shell was asked to quit while an item was still being kept. The thread goes with the process, so the shell waits; Ctrl-C leaves without the item. |
| `This item is being cached already.` | The same item was asked for again while it was queued or being worked on. One item is one job, so nothing is queued twice. |
| `This item is cached already.` | The same item was asked for again after the cache took it. |
| `Caching failed: <reason>` | The download or the transcription gave up. The queue goes on with the next item, the playback carries on, and the item can be asked for again. |
| `A live broadcast cannot be cached while it airs; wait for the video of it.` | A broadcast was marked for download. It has no finished audio to keep. |
| `A broadcast is prepared by playing it; --no-play leaves nothing to do.` | `--no-play` on a broadcast. |
| `mpv could not load that stream; trying once more...` | The retry after exit status 2. |
| `YouTube is rate-limiting this video's captions (HTTP 429); trying again in a few minutes usually works` | Every caption track was refused. |
| `This terminal cannot render text at <n>x; captions stay at normal size.` | Scaled captions were requested on a terminal that cannot render them. |
| `the feed '<name>' already points at <url>` | `--add-feed` was given a name another URL is saved under. Save under another `--name`, or remove that feed first. |
