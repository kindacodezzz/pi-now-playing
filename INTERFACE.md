# Pi Now-Playing Display — shared interface

Goal: a Raspberry Pi Zero 2 W with a 2.13" e-paper HAT plugs into the user's Windows PC over USB and shows what is currently playing (YouTube, Amazon Music, and other media).

## Link
- The Pi acts as a USB serial gadget (CDC-ACM, e.g. `g_serial` or a configfs gadget) on its USB data port.
- The PC sees it as a COM port. The Windows app must auto-detect it and reconnect on unplug/replug.
- Handshake: when the PC opens the port it sends `{"type":"hello"}` and the Pi replies `{"type":"hello","device":"pi-now-playing","v":1}`. The PC uses this reply to identify the right COM port.
- Baud rate 115200 (nominal for CDC).

## Messages (PC -> Pi)
One JSON object per line, UTF-8, newline-terminated.

```json
{"type":"now_playing","v":1,"title":"Song","artist":"Artist","album":"Album","source":"YouTube","status":"playing","position":42,"duration":215}
```

- `status`: `playing`, `paused`, or `stopped`
- `position` and `duration` are integer seconds, or `null` if unknown
- `album` may be an empty string
- `source` is a human-readable app name, e.g. `YouTube`, `Amazon Music`
- Send immediately on any change of title, artist, album, source, or status, and a heartbeat every 15 seconds while connected.
- Also send immediately when the position jumps by more than 3 seconds (a seek), so the Pi bar can snap without waiting for the next heartbeat.

## Optional messages (PC -> Pi)

Unknown types are ignored, so mixed old and new versions keep working.

Time, sent after the handshake and with each heartbeat:

```json
{"type":"time","v":1,"unix":1798522860,"utc_offset":-360,"tz":"Central Standard Time"}
```

- `unix` is UTC seconds. `utc_offset` is minutes east of UTC, so daylight saving is included.

Display settings, sent after the handshake and whenever the Windows control window changes them:

```json
{"type":"settings","v":1,"layout":"side","clock":"on","clock_after":120,"clock_style":"split","clock_format":12,"paused_idle":true,"update_seconds":1}
```

- `layout`: `side` (bar under the artist), `bottom` (full-width bar), or `off` (original layout)
- `clock_after`: seconds before the idle clock, or `0` to turn the clock off
- `clock_style`: `split` or `big`
- `clock_format`: `12` or `24`
- `update_seconds`: bar cadence while playing, `1`, `5`, or `15`. Default `1`.
- `lyrics`: `true` to show synced lyrics full-screen when a line is available. Default off.

Current lyric line, sent only when the line changes:

```json
{"type":"lyric","v":1,"key":"Song|Artist","line":"The current line"}
```

If a player publishes no timeline, the PC may fill `position` and `duration` from a matched track length and a local timer, and set `"estimated": true`.

## Pi behavior
- Redraw only when the displayed content meaningfully changes. Do not redraw every second; e-paper refreshes are slow. Prefer partial refresh where supported.
- While a song with a known duration is playing, the bar may tick once per second by default. The panel is refreshed only when the bar moved or the time text changed. The official V4 driver partial-refreshes the whole frame; it has no clean windowed update, so bar ticks use a full-frame partial refresh and stay in partial mode.
- While a song is playing, the only full refreshes are once at each track change, and a safety full refresh if the same track has played for 15 minutes without one. Pause, resume, seek, and bar ticks do not trigger a count-based full refresh.
- The idle clock, waiting screen, and nothing-playing screen keep the existing full-refresh policy.
- If no message arrives for 45 seconds, show a disconnected/waiting screen.
- After 2 minutes stopped, paused, or disconnected, show the clock unless the clock is turned off.

## Folders
- Windows app: `windows/`
- Pi software: `pi/`
- Setup guide: `SETUP.md`

## Display
The screen shows the album cover, song title, artist, and, when duration is known, a progress bar with the time left. After idle time it can show a clock. Source and album are sent in the protocol but are not drawn.

### Artwork (PC -> Pi)
Sent once whenever the artwork changes, right after the matching `now_playing` message:

```json
{"type":"artwork","v":1,"key":"title|artist","format":"png","data":"<base64>"}
```

- `key` is `title + "|" + artist` from the `now_playing` message it belongs to.
- `data` is a base64-encoded PNG, resized by the PC to 122x122 pixels (grayscale or color; the Pi dithers it for e-paper).
- If there is no artwork, send `"data": null`.
- The Pi keeps the last artwork whose key matches the current track.
- Heartbeats do not resend artwork. Resend the current artwork after each new hello handshake.
