# Video quality adapts on a sustained stall

Network video steps down one rung of the height ladder when playback has started and then stays stalled waiting for its buffer. It saves its position, restarts at that position, and keeps the audio the captions were timed against. Adaptive quality is on by default and has no separate switch; the user's height cap is the top rung. Broadcasts and local files are left alone, and a source that cannot supply a lower stream keeps the current one.

## Reasons

- A stalled video is worse than a lower resolution that keeps playing, and the session already saves positions and can restart from them.
- mpv is handed formats by yt-dlp rather than an adaptation manifest, so switching quality means restarting at the saved position rather than switching segments in place.
- Captions are timed absolutely and the transcript is reused, so the restart does not lose them.
- One step per sustained stall bounds the restarts and reaches the floor without a tight loop.

## Considered Options

- Keeping quality fixed for a run. Rejected: a poor connection then leaves playback stalled with nothing the run can do.
- Implementing manifest-level adaptive bitrate switching in subcast. Rejected: it duplicates the demuxer and depends on each site's formats.
- Reloading at a lower height on every short buffer underrun. Rejected: a sustained stall is the signal that the current rung cannot keep up, while startup and seeking should not change quality.
