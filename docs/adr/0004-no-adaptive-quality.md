# Quality is fixed for a run

Subcast chooses what to play before an item starts and does not change its quality while it plays. Adaptive bitrate switching and mid-playback downgrades are abandoned and are not planned.

## Reasons

- mpv delegates page extraction to yt-dlp, which hands it a selected format rather than an adaptation manifest with switchable segments. There is no ladder for subcast to switch.
- Reloading the stream at another height interrupts playback and needs a position round trip. A failed reload costs more than a shallow buffer would have.
- Captions must belong to the copy that plays. Restarting on another rendition risks captions timed against a different copy, which is the same reason a podcast's published transcript is not used.
- The measurements available are the session's own report: time to first play, buffer stalls and the requested format. They tune the buffer profile and the initial quality, not a runtime switcher.

## Considered Options

- Implementing adaptive selection in subcast. It would duplicate what a manifest player does and depend on each site's formats.
- Reloading at a lower height after sustained stalls. Rejected as disruptive and dependent on telemetry that does not justify the complexity.
- Keeping the height fixed for a run, with a lower `--quality` chosen for the next run. This is the decision.
