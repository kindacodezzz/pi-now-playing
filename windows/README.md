# Pi Now-Playing companion (Windows)

This small background app runs on your Windows PC. It reads what Windows says is
currently playing (YouTube, Amazon Music, Spotify, VLC, and so on) and sends it
over USB to the Raspberry Pi now-playing display. It follows the shared
`INTERFACE.md` protocol, including the 122x122 album-art message, the PC clock,
and display settings from the control window.

Full setup steps are in [SETUP.md](../SETUP.md).

## Requirements

- Windows 10 or Windows 11.
- Python 3.11 or newer from <https://www.python.org/downloads/>. On the first
  installer screen, tick **Add python.exe to PATH**.
- Internet access during install, so the Python packages can be downloaded:
  pyserial, Pillow, and the WinRT media-control packages.
- The Pi set up as a USB serial gadget and plugged into the PC with a USB data
  cable. A charge-only cable will not work.

## Install

1. Copy this `windows` folder to the PC, for example to Downloads.
2. Double-click **install.bat**.
3. Wait for "Done", then press a key to close the window.

The installer:

- copies the app to `%LOCALAPPDATA%\PiNowPlaying`;
- copies the default settings file `config.ini` there, unless one already exists
  (an update never overwrites your settings);
- creates a private Python environment there, so your other Python installs are not changed;
- adds a shortcut named **Pi Now-Playing** to your Startup folder, so the app starts hidden each time you log in;
- adds a shortcut named **Pi Now-Playing On-Off** to your Desktop and to your Start Menu;
- switches the app ON (an install or update clears a previous "off" state);
- starts the app right away.

No administrator rights are needed. Running install.bat again updates an existing install.
To install or update without the final "press any key" pause, run `install.bat /nopause`.

## Check that it is working

Double-click **check.bat**. It shows:

- whether the companion is running;
- the last lines of the log;
- the serial ports it can see, what is playing right now, and whether artwork was found.

The log file is `%LOCALAPPDATA%\PiNowPlaying\logs\companion.log`. You can paste
`%LOCALAPPDATA%\PiNowPlaying\logs` into the File Explorer address bar to open it.
When the Pi is connected, the log contains a line like `Connected to Pi on COM7`.

While the background app is running it holds the Pi's COM port, so the port test
in check.bat may say the Pi was not found even though everything works. Trust the
log line instead.

To watch it live, stop the background copy (or log out and back in later) and run:

```
%LOCALAPPDATA%\PiNowPlaying\venv\Scripts\python.exe -m pinowplaying --console --verbose
```

from `%LOCALAPPDATA%\PiNowPlaying`. Add `--port COM7` if you want it to try one
port first. The port still has to answer the handshake.

## Turning it on and off

Double-click **Pi Now-Playing On-Off** on your Desktop, or find it in the Start
Menu (under All apps). The shortcut opens a small control window. Opening it
again brings the same window forward.

The large button turns the companion **ON** or **OFF**. The window also sets the
now-playing layout, bar update interval, clock delay, clock style, 12/24-hour
format, and whether a paused song counts toward the clock. Those choices apply to the Pi live and are
saved on both sides.

The shortcut has a blue power-button icon. Existing pinned shortcuts keep
working after an update because they still launch `--toggle`, which now opens
the window. The window uses the Windows API directly and does not need tkinter.
If the window cannot open, the failure is written to the log and the shortcut
falls back to the plain on/off toggle.

When switched off, the app stops and releases the Pi's USB serial (COM) port.
The off state is remembered: a file named `disabled` is kept in
`%LOCALAPPDATA%\PiNowPlaying`, and while it exists the automatic start at login
does nothing. The app stays off after a restart or after you sign out and back
in, until you open the control window and turn it on. Switching on deletes
that file and starts the app.

Opening the shortcut again brings the existing control window forward.
Running install.bat (install or update) switches the companion ON.

To check or change the state without a message box, from a terminal:

```
cd %LOCALAPPDATA%\PiNowPlaying
venv\Scripts\python.exe -m pinowplaying --status
venv\Scripts\python.exe -m pinowplaying --off --quiet
venv\Scripts\python.exe -m pinowplaying --on --quiet
venv\Scripts\python.exe -m pinowplaying --toggle --quiet
venv\Scripts\python.exe -m pinowplaying --ui
```

`--toggle` without `--quiet` opens the control window. `--toggle --quiet` still
switches immediately for scripts.

`--status` prints `State: ON` or `State: OFF`, whether it is running, and whether
it is switched off.

## Cover art

The cover comes from the Windows media session thumbnail. The app reads it with
the normal stream read and, if that fails, tries again with a second method
(DataReader). If a later read for the same song fails or comes back empty, the
cover already received for that song is kept.

If Windows provides no usable cover, for example with some Amazon Music or
browser sessions, the app can look one up online about 3 seconds after the song
starts:

1. the iTunes Search API (Apple);
2. if that finds nothing, MusicBrainz plus the Cover Art Archive.

Both are free and need no account or key. Before searching, YouTube-style extras
are removed from the search text only, such as "(Official Video)",
"(Official Audio)", "[Lyrics]", an "Artist - " prefix, and "VEVO" or "- Topic"
in channel names. The artwork key sent to the Pi stays the original
`title|artist`. A result is used only when both the title and the artist closely
match; otherwise no cover is sent. The lookup runs in the background, so it never
delays sending or heartbeats, and results are cached. A cover from Windows is
always preferred over an online one. The online cover is sent with the normal
`artwork` message.

Privacy: the song title and artist are sent to Apple (iTunes Search), and to
MusicBrainz and the Cover Art Archive if iTunes has no match, only when Windows
provides no cover. Nothing is sent online when Windows provides the cover.

To turn the online lookup off, edit `%LOCALAPPDATA%\PiNowPlaying\config.ini`:

```
[artwork]
online_lookup = no
```

Then sign out and back in, or restart the companion. It is on by default.

## Uninstall

Double-click **uninstall.bat**. It stops the app, removes the Startup shortcut
and both **Pi Now-Playing On-Off** shortcuts (Desktop and Start Menu), and
deletes `%LOCALAPPDATA%\PiNowPlaying`. Python itself stays installed.

## What it sends

- `now_playing`: title, artist, album, source, status, position, and duration. It is
  sent as soon as the title, artist, album, source, or status changes, when the
  position jumps by more than 3 seconds, every 15 seconds as a heartbeat, and
  right after connecting. If nothing is playing, it sends status `stopped`.
- `time`: UTC seconds and the local UTC offset, after connecting and with each
  heartbeat, so the Pi clock can show the correct local time.
- `settings`: layout and clock options from the control window, after connecting
  and whenever those options change. An older Pi ignores these extra messages.
- `artwork`: a 122x122 PNG as base64, with key `title|artist`. It is sent right
  after the matching `now_playing` when the track or the artwork changes, and
  again after each reconnect. Heartbeats do not resend it. If there is no
  artwork, `data` is `null`. Wide images such as YouTube 16:9 thumbnails are
  center-cropped to a square, not stretched. Browsers often supply the thumbnail
  a moment after the title, so the app keeps checking for about 10 seconds after
  a track change and sends the artwork if it shows up late.

## Limitations

- The source name for YouTube or Amazon Music in a browser comes from the
  browser window titles. If the playing tab is in the background and no window
  title names the site, the app uses the last site it detected for that browser.
  That can be wrong if you switch between YouTube and another site in the same
  browser without the tab ever being visible. Otherwise the browser name is used,
  for example "Google Chrome".
- Position is estimated from the time Windows last reported it. Some apps report
  the position rarely, so the estimate can drift until the next report. Live
  streams usually have no duration.
- Amazon Music for Windows has been reported to publish limited media info. If it
  publishes nothing, the display shows stopped or empty.
- If neither Windows nor the online lookup finds a cover, artwork is sent as `null`
  and the Pi shows a placeholder. Online matching needs an artist, unless the
  title is in "Artist - Song" form. YouTube videos that are not songs normally get
  no online cover, by design.
- A browser can briefly hand over the previous song's thumbnail right after a
  track change. The app cannot always tell, so the old cover may show briefly.
- The online services can be slow or temporarily unavailable (MusicBrainz
  sometimes answers "503 Service Temporarily Unavailable").
- Only one copy runs at a time. Starting it again does nothing.
- This companion has been run successfully on Windows 11 with Python 3.12,
  talking to a Raspberry Pi Zero 2 W with a V4 HAT. Other Windows and Python
  versions have not been hardware-tested here.

## Files

- `install.bat`, `uninstall.bat`, `check.bat`
- `toggle.ico`: icon for the On-Off shortcuts
- `requirements.txt`
- `config.ini`: default settings (online cover lookup, clock, and layout)
- `pinowplaying\control.py` and `settings.py`: the control window and saved display options
- `pinowplaying\`: the app (`python -m pinowplaying`), including `toggle.py` (the on/off switch)
- `tests\`: unit tests (`python -m unittest discover -s tests -v`)
