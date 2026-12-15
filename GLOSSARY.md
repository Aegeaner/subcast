# subcast

The language of listening to and keeping audio and video episodes: how a site is read, what a feed lists, and how one item becomes playback with captions.

## Language

**Source**:
A site's pipeline for one kind of address: how it lists what a URL points at, and how it turns one item into something playable.
_Avoid_: Provider, backend, adapter

**Feed**:
A saved listing the user comes back to, addressed by a name rather than a URL.
_Avoid_: Channel, subscription, favourite

**Listing**:
A URL that points at many items, such as a channel, playlist, programme, series, schedule or podcast feed.
_Avoid_: Catalogue, collection, feed (when not a saved **Feed**)

**Item**:
One playable entry from a **Listing**: an episode, video or clip before or after its stream address is resolved.
_Avoid_: Media, episode (for video), track

**Episode**:
A single broadcast or programme instalment in a **Listing**.
_Avoid_: Show, item (when the audio kind matters)

**Broadcast**:
An item playing as it airs rather than from a finished file.
_Avoid_: Live stream, live feed

**Segment**:
A named part of an **Episode**, taken from the publisher's clip list or chapter marks.
_Avoid_: Chapter (when the publisher's segments are meant), section

**Caption**:
One timed line of spoken words shown over playback.
_Avoid_: Subtitle (in prose), subtitle line

**Transcript**:
The timed record of an **Episode**'s words, from published captions or local hearing, kept so a replay does not hear it again.
_Avoid_: Subtitles file, SRT (when the record itself is meant)

**Run**:
One invocation of subcast, from finding a **Listing** through preparing and playing an **Item**.
_Avoid_: Command, session (outside the **Shell**)

**Shell**:
The interactive session subcast opens with no arguments, which turns typed or chosen commands into **Runs**.
_Avoid_: REPL, CLI (for the session)

**Browser**:
The terminal screens that move from the saved **Feed** list to a **Feed**'s **Episodes** and then to playback.
_Avoid_: File browser, menu system

**Cache**:
The per-**Item** files kept between **Runs**: audio, **Transcript**, **Captions**, **Segments** and playback position.
_Avoid_: Store, storage, temp files
