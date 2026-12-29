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

## Pi behavior
- Redraw only when the displayed content meaningfully changes. Do not redraw every second; e-paper refreshes are slow. Prefer partial refresh where supported.
- If no message arrives for 45 seconds, show a disconnected/waiting screen.

## Folders
- Windows app: `windows/`
- Pi software: `pi/`
- Setup guide: `SETUP.md`

## Display
The screen shows the album cover, song title, and artist. Progress, source, and other extras are sent in the protocol but are not drawn.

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
