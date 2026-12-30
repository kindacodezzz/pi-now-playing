# Setup guide

This guide walks through building Pi Now-Playing from a downloaded GitHub ZIP to daily use. It is written for a first-time builder. Every command is spelled out, and each one says whether it runs in **PowerShell on Windows** or in the **SSH session** on the Pi.

The project has been run successfully on Windows 11 with Python 3.12, a Raspberry Pi Zero 2 W, and a Waveshare 2.13" black/white V4 HAT. Other combinations are described where the code supports them, but they have not been hardware-tested here.

**Example names used throughout**

| What | Example used in this guide |
|---|---|
| GitHub repository | `https://github.com/kindacodezzz/pi-now-playing` |
| Downloaded ZIP | `pi-now-playing-main.zip` in `Downloads` |
| Extracted folder | `C:\Users\alex\Downloads\pi-now-playing-main` |
| Pi hostname | `pinowplaying` |
| Pi username | `alex` |
| Windows user folder | `C:\Users\alex` |

Replace `alex` and the folder path with your own names. Keep the quotes in PowerShell paths.

---

## Contents

1. [What you need](#1-what-you-need)
2. [Download the project from GitHub](#2-download-the-project-from-github)
3. [Flash the microSD card](#3-flash-the-microsd-card)
4. [Attach the e-paper HAT](#4-attach-the-e-paper-hat)
5. [First boot and SSH](#5-first-boot-and-ssh)
6. [Copy the Pi software](#6-copy-the-pi-software)
7. [Choose the HAT driver](#7-choose-the-hat-driver)
8. [Install the Pi software](#8-install-the-pi-software)
9. [Install the Windows app](#9-install-the-windows-app)
10. [Plug the Pi into the PC](#10-plug-the-pi-into-the-pc)
11. [Daily use](#11-daily-use)
12. [The on/off switch](#12-the-on-off-switch)
13. [Album covers and the online cover lookup](#13-album-covers-and-the-online-cover-lookup)
14. [Customization](#14-customization)
15. [Updating](#15-updating)
16. [Troubleshooting](#16-troubleshooting)
17. [Uninstalling](#17-uninstalling)

---

## 1. What you need

**Hardware** — see [PARTS.md](PARTS.md) for Amazon links.

- Raspberry Pi Zero 2 W. The **WH** version with a pre-soldered 40-pin header is recommended.
- Waveshare 2.13" e-paper HAT. The default is the black/white **V4**.
- 40-pin GPIO header on the Pi. If the board has no pins, solder or otherwise fit a header first.
- 32 GB microSD card. Everything on it will be erased.
- A way to read the microSD card on the Windows PC: a built-in slot, or a USB microSD card reader.
- A micro-USB **data** cable. Charge-only cables will not work.
- A 2.4 GHz Wi-Fi network. The Zero 2 W does not use 5 GHz.
- Internet access on the PC, and on the Pi during install.

**Software**

- Raspberry Pi Imager: [https://www.raspberrypi.com/software/](https://www.raspberrypi.com/software/)
- Python 3.11 or newer for Windows: [https://www.python.org/downloads/](https://www.python.org/downloads/)
- PowerShell, which is built into Windows 10 and 11 and includes `ssh` and `scp`.

---

## 2. Download the project from GitHub

Do this on the Windows PC.

1. Open [https://github.com/kindacodezzz/pi-now-playing](https://github.com/kindacodezzz/pi-now-playing) in a browser.
2. Click the green **Code** button.
3. Click **Download ZIP**.
4. Save the file. It is usually named `pi-now-playing-main.zip` and lands in `Downloads`.
5. Open File Explorer and go to `Downloads`.
6. Right-click `pi-now-playing-main.zip` and choose **Extract All...**.
7. Extract it to `Downloads`. You should now have a folder named `pi-now-playing-main`.
8. Open that folder. You should see `pi`, `windows`, `README.md`, `SETUP.md`, `PARTS.md`, and `INTERFACE.md`.

The ZIP **must be extracted**. Commands later in this guide copy the `pi` folder from the extracted directory. If you point `scp` at the ZIP file, or at a folder that does not exist, Windows reports `No such file or directory`.

If your extracted folder has a different name, use that name in every path below.

To confirm the extracted path, open **PowerShell** and run:

```powershell
Get-ChildItem "$HOME\Downloads\pi-now-playing-main"
```

You should see `pi`, `windows`, and the markdown files.

---

## 3. Flash the microSD card

The Pi software expects **Raspberry Pi OS based on Debian Bookworm or Trixie**. **Lite** is enough, and is a good choice because this Pi runs without a monitor or keyboard.

These steps follow Raspberry Pi Imager's wizard: **Device → OS → Storage → Customisation → Writing**.

1. Download and install Raspberry Pi Imager from [https://www.raspberrypi.com/software/](https://www.raspberrypi.com/software/), then start it.
2. Put the microSD card into the PC's card reader.
3. **Device:** choose **Raspberry Pi Zero 2 W**, then click **Next**.
4. **OS:** choose **Raspberry Pi OS (other)**, then **Raspberry Pi OS Lite (64-bit)** or the Lite 32-bit version. Click **Next**.
5. **Storage:** choose the microSD card. Check the size, about 32 GB, so you pick the right drive. **Everything on the chosen drive will be erased.** Click **Next**.
6. **Customisation:** fill in each sub-step, then click **Next**:
   - **Hostname:** `pinowplaying`. You will later connect to `pinowplaying.local`.
   - **Localisation:** choose your capital city. This also sets the time zone and Wi-Fi country.
   - **User:** enter a username and password. The username must be lowercase. This guide uses `alex`. **Write both down.**
   - **Wi-Fi:** enter the 2.4 GHz network name and password. Tick **Hidden SSID** if the network hides its name.
   - **Remote access:** turn on **Enable SSH** and choose **Use password authentication**.
   - If **Secure Boot** or **Raspberry Pi Connect** appears, you can leave those unchanged.
7. **Writing:** check the summary, click **Write**, then confirm with **I understand, erase and write**. Allow the Windows permission prompt if it appears.
8. Wait for writing and verification to finish. Click **Finish**.
9. Eject the card if Imager did not already eject it, then take it out of the reader.

---

## 4. Attach the e-paper HAT

Do this with **no power** connected to the Pi.

1. Unplug any USB cable from the Pi.
2. If the Pi has no GPIO pins, fit a 40-pin header first. The HAT cannot plug onto an empty footprint.
3. Hold the HAT above the Pi so its 40-pin socket lines up with **all 40 pins**. The socket must not be shifted by one pin or one row.
4. Press it down gently and evenly until it is fully seated.
5. Look at the pins from the side. Every pin should be in the socket. None should be bent or left sticking out beside it.

The e-paper screen can look blank, or keep an old image, until the software draws on it. That is normal.

Look at the version label on the back of the HAT or panel now. You will need it in [Choose the HAT driver](#7-choose-the-hat-driver). If the label says **V4** and the screen is black and white, you can leave the default driver.

---

## 5. First boot and SSH

### 5a. First boot

1. With the HAT attached, insert the microSD card into the slot on the underside of the Pi.
2. Power the Pi. For this first setup you can use either micro-USB port, or plug it into the PC. Use a decent USB power source.
3. Wait **2 to 5 minutes**. The first boot sets up the username, Wi-Fi, and SSH, and may restart once.

### 5b. Connect over SSH

SSH opens a text terminal on the Pi from the PC.

1. On Windows, open **PowerShell** (Start menu, type `PowerShell`).
2. Connect with the hostname and username from Imager:

   ```powershell
   ssh alex@pinowplaying.local
   ```

3. The first time, SSH asks whether you trust the device. Type `yes` and press Enter.
4. Enter the Pi password. **Nothing appears while you type the password.** That is normal. Press Enter.
5. You should now see a prompt ending in `$`, for example `alex@pinowplaying:~ $`. Commands typed after this run **on the Pi**, in the SSH session.

If `pinowplaying.local` fails, see [Can't connect to the Pi over SSH](#cant-connect-to-the-pi-over-ssh).

Leave this SSH window open. Later steps that say **in the SSH session** mean this window.

---

## 6. Copy the Pi software

1. On Windows, open a **second** PowerShell window. Leave the SSH window open.
2. Copy the extracted `pi` folder to the Pi. This command runs in **PowerShell on Windows**:

   ```powershell
   scp -r "$HOME\Downloads\pi-now-playing-main\pi" alex@pinowplaying.local:~/
   ```

   Enter the Pi password when asked. When it finishes, the Pi has a folder `/home/alex/pi`.

   If the path contains spaces, keep the quotes. If `scp` says `stat local ... No such file or directory`, the ZIP was not extracted, or the folder name is not `pi-now-playing-main`. Check the real path with:

   ```powershell
   Get-ChildItem "$HOME\Downloads"
   ```

   Then run `scp` again with the correct extracted folder name.

3. Check that the files arrived. This command runs **in the SSH session**:

   ```bash
   ls ~/pi
   ```

   You should see `install.sh`, `now_playing.py`, `config.ini`, `README.md`, and the other Pi files.

---

## 7. Choose the HAT driver

The installer writes a settings file at `/etc/pi-now-playing/config.ini`. The default driver is **`epd2in13_V4`**.

Look at the version label on the back of the HAT or panel, then pick the matching driver:

| Label / panel | Driver name | Colours | Partial refresh |
|---|---|---|---|
| 2.13" HAT, original (V1) | `epd2in13` | black/white | yes |
| V2 | `epd2in13_V2` | black/white | yes |
| V3 | `epd2in13_V3` | black/white | yes |
| **V4 (default)** | **`epd2in13_V4`** | **black/white** | **yes** |
| B / C (older) | `epd2in13bc` | black/white/red | no |
| B V3 | `epd2in13b_V3` | black/white/red | no |
| B V4 | `epd2in13b_V4` | black/white/red | no |
| D (flexible) | `epd2in13d` | black/white | no |
| G | `epd2in13g` | black/white/red/yellow | no |

Short aliases such as `v3`, `v4`, `b`, `d`, and `g` also work.

**If you have a V4 black/white HAT**, skip ahead to [Install the Pi software](#8-install-the-pi-software). The default is already V4.

**If you have a different revision**, install with that driver. For example, for a V3 panel, run this **in the SSH session**:

```bash
cd ~/pi
sudo DRIVER=epd2in13_V3 bash install.sh
```

For a B V4 panel:

```bash
cd ~/pi
sudo DRIVER=epd2in13b_V4 bash install.sh
```

For a G panel:

```bash
cd ~/pi
sudo DRIVER=epd2in13g bash install.sh
```

`DRIVER=` is applied on the first install. If a settings file already exists, add `FORCE_DRIVER=1` as well:

```bash
cd ~/pi
sudo DRIVER=epd2in13_V3 FORCE_DRIVER=1 bash install.sh
```

You can also change the driver after install. See [Customization](#14-customization).

Tri-colour and four-colour panels have no partial refresh, so every change is a full, slower refresh.

---

## 8. Install the Pi software

The Pi needs internet access for this step.

1. In the SSH session, go into the folder:

   ```bash
   cd ~/pi
   ```

2. Run the installer. For the default V4 HAT:

   ```bash
   sudo bash install.sh
   ```

   `bash install.sh` works even if the executable flag was lost while copying from Windows. If the flag is intact, `sudo ./install.sh` also works.

   Enter the Pi password if asked. The install downloads packages and the Waveshare drivers, so it can take several minutes.

3. Watch the output. It should end with lines like:

   ```
   ==> Done. If this is the first install, reboot so the USB gadget overlay loads: sudo reboot
   ==> Then check: systemctl status pi-now-playing && ls -l /dev/ttyGS0
   ```

   If you see `WARNING: could not download Waveshare drivers (no network?)`, fix the internet connection and run the installer again. It is safe to re-run.

4. Reboot the Pi. In the SSH session:

   ```bash
   sudo reboot
   ```

   The SSH connection closes. Wait about a minute, then reconnect from **PowerShell on Windows**:

   ```powershell
   ssh alex@pinowplaying.local
   ```

5. Check that everything started. In the SSH session:

   ```bash
   systemctl status pi-now-playing usb-gadget-now-playing
   ls -l /dev/ttyGS0
   ```

   - `pi-now-playing` should say `active (running)`.
   - `usb-gadget-now-playing` should say `active (exited)`.
   - `/dev/ttyGS0` should be listed. It may only appear once the Pi is plugged into the PC's USB data port.
   - Press `q` to leave the status screen.

**What the installer does**

- Installs Python 3, Pillow, NumPy, spidev, gpiozero/lgpio, and fonts (DejaVu, plus Noto and Noto CJK for Japanese, Chinese, and Korean titles).
- Copies the app to `/opt/pi-now-playing` and creates `/etc/pi-now-playing/config.ini`. An existing settings file is kept.
- Downloads the official Waveshare `waveshare_epd` drivers into `/opt/pi-now-playing/vendor`.
- Turns on SPI and USB gadget mode in `/boot/firmware/config.txt`, and loads the `dwc2` and `libcomposite` modules at boot. It saves a backup of the original as `config.txt.pi-now-playing.bak`.
- Sets up the USB serial gadget (`usb-gadget-now-playing.service`), which creates `/dev/ttyGS0`.
- Makes sure no login prompt uses that serial port.
- Enables and starts `pi-now-playing.service`.

The installer looks specifically for `dtoverlay=dwc2,dr_mode=peripheral`. Stock Raspberry Pi OS `config.txt` already contains a `dtoverlay=dwc2,dr_mode=host` line under a `[cm5]` section. That host-mode line does **not** apply to a Zero 2 W. The installer still adds the peripheral-mode line the Zero needs. After a successful install and reboot, this command in the SSH session should print the peripheral line:

```bash
grep dwc2 /boot/firmware/config.txt
```

After install, the screen should show **Waiting for PC** until the Windows app connects.

---

## 9. Install the Windows app

1. Install Python 3.11 or newer if it is not already installed:
   1. Download the latest Python 3 installer from [https://www.python.org/downloads/](https://www.python.org/downloads/).
   2. Run it. On the first screen, **tick "Add python.exe to PATH"**.
   3. Click **Install Now** and finish.
2. Open the extracted `windows` folder, for example `C:\Users\alex\Downloads\pi-now-playing-main\windows`.
3. Double-click **install.bat**. If Windows shows a SmartScreen warning, choose **More info → Run anyway** only if you trust the source.
4. A black window shows the progress. It needs internet to download Python packages. Wait for **Done.**, then press a key to close it.

No administrator rights are needed.

To confirm Python is available, run this in **PowerShell on Windows**:

```powershell
py -3 --version
```

or:

```powershell
python --version
```

You want 3.11 or newer. This project has been run with Python 3.12.

**What install.bat does**

- Copies the app to `%LOCALAPPDATA%\PiNowPlaying`.
- Copies `toggle.ico` and `uninstall.bat` there.
- Copies the default `config.ini` unless one already exists. An update never overwrites your settings.
- Creates a private Python environment there.
- Adds a shortcut named **Pi Now-Playing** to the Startup folder, so the app starts hidden at login.
- Adds a shortcut named **Pi Now-Playing On-Off** to the Desktop and the Start menu.
- Switches the app ON. An install or update clears a previous off state.
- Starts the app right away, hidden.

Running `install.bat` again later updates an existing install. It stops the running app first and starts it again afterwards.

A Windows user name that contains an apostrophe, such as `O'Brien`, can break the install scripts.

---

## 10. Plug the Pi into the PC

The Pi Zero 2 W has **two** micro-USB ports:

- **PWR IN**: the outer port, at the end of the board nearest the corner. Power only.
- **USB**: the **inner port, nearer the middle of the board**. This is the data port.

1. Use the micro-USB **data** cable.
2. Plug the micro-USB end into the **USB** port, not PWR IN.
3. Plug the other end into the PC.

The USB data port also powers the Pi, so one cable is enough.

When connected, Windows sees the Pi as a COM port named **USB Serial Device**. The Windows app finds it by sending a hello message and checking the reply. The first time, Windows may take a minute to set up the driver.

Play a song. The screen should change from **Waiting for PC** to the cover, title, artist, and a time-left bar when the player reports a duration.

---

## 11. Daily use

- **Starting:** the Windows app starts hidden when you log in, unless you switched it off. The Pi starts its display when it powers up. Plug the Pi in and play something.
- **What the screen shows:**
  - Album cover on the left, song title and artist on the right, and a time-left bar when the duration is known. The bar freezes while paused. By default it may update once a second, and only when the picture actually changes. A new song does a full refresh.
  - **Nothing playing** when playback is stopped or nothing is open.
  - **Waiting for PC** when the PC app is not connected. If nothing arrives from the PC for 45 seconds, the Pi goes back to this screen.
  - After **2 minutes** stopped, paused, or disconnected, a clock appears. Playing a song returns to the cover promptly.
  - If a song has no cover, a music-note placeholder is shown unless you turn that off.
  - If a player such as a browser session does not report a duration, the bar is hidden.
- **Timing:** after a song change the Pi waits up to 1.5 seconds for the cover so the song and cover appear together. If the cover arrives later, the screen refreshes a second time.
- **Checking it works:** double-click **check.bat** in the `windows` folder. While the background app is running it holds the Pi's port, so the port test may say the Pi was **not found** even though everything works. Look for a line like `Connected to Pi on COM7` in the log instead.
- **The log file:** `%LOCALAPPDATA%\PiNowPlaying\logs\companion.log`.
- **Stopping:** unplug the Pi whenever you like, or shut down the PC. E-paper keeps its image without power.

To read the last log lines, run this in **PowerShell on Windows**:

```powershell
Get-Content "$env:LOCALAPPDATA\PiNowPlaying\logs\companion.log" -Tail 30
```

---

## 12. The on/off switch

After `install.bat` finishes, Windows has a shortcut named **Pi Now-Playing On-Off**:

- on the **Desktop**
- in the **Start** menu, under All apps

The shortcut has a blue power-button icon. The file `toggle.ico` is **only that icon**. It is not a program you run by itself.

### Using the shortcut

Double-click **Pi Now-Playing On-Off**. A small control window opens. Opening the shortcut again brings that same window forward instead of opening a second copy.

The large button turns the companion **ON** or **OFF**. The same window also sets:

- now-playing layout: bar under the artist, full-width bottom bar, or the original layout with no bar
- bar update interval: every 1 second (default), 5 seconds, or 15 seconds
- how long to wait before the clock: 30 seconds, 1, 2, 5, or 10 minutes, or Off
- clock style: time and date side by side, or a big centered time
- 12-hour or 24-hour time
- whether a paused song counts toward the clock delay

Changes are saved on the PC and applied to the Pi without SSH or a reinstall. The Pi keeps the last settings if the PC is disconnected or the Pi reboots.

When the companion is off, the app stops and releases the Pi's USB connection. The Pi goes back to **Waiting for PC** after about 45 seconds, then to the clock after the idle delay.

Existing Desktop, Start menu, and pinned taskbar shortcuts keep working after an update. They still launch `--toggle`, which now opens this window. If the window cannot open, the error is written to the log and the shortcut falls back to switching the companion on or off.

**Off stays off.** The setting is saved in `%LOCALAPPDATA%\PiNowPlaying\disabled`. The app does not start again when you restart the PC or log in. It stays off until you open the control window and turn it on.

Opening the shortcut a second time brings the existing control window forward. It does not open a duplicate window.

Running `install.bat` again switches the app back ON.

### Pin the shortcut to the taskbar

On Windows 11:

1. Find **Pi Now-Playing On-Off** on the Desktop, or in Start → All apps.
2. Right-click it.
3. If you see **Pin to taskbar**, click it.
4. If you do not see that item, click **Show more options**, then **Pin to taskbar**.

You can also drag the Desktop shortcut onto the taskbar if Windows allows it.

### Command-line options

These commands run in **PowerShell on Windows**. They talk to the installed copy, not to the downloaded ZIP.

Check the current state:

```powershell
cd "$env:LOCALAPPDATA\PiNowPlaying"
.\venv\Scripts\python.exe -m pinowplaying --status
```

`--status` prints `State: ON` or `State: OFF`, whether the app is running, and whether it is switched off.

Switch off, with no message box:

```powershell
cd "$env:LOCALAPPDATA\PiNowPlaying"
.\venv\Scripts\python.exe -m pinowplaying --off --quiet
```

Switch on, with no message box:

```powershell
cd "$env:LOCALAPPDATA\PiNowPlaying"
.\venv\Scripts\python.exe -m pinowplaying --on --quiet
```

Toggle immediately, with no window:

```powershell
cd "$env:LOCALAPPDATA\PiNowPlaying"
.\venv\Scripts\python.exe -m pinowplaying --toggle --quiet
```

`--toggle` without `--quiet` opens the control window, which is what the shortcut does. `--quiet` prints the result and skips the window. `--on` and `--off` switch immediately, even inside the 2-second double-click window. `--ui` also opens the control window.

---

## 13. Album covers and the online cover lookup

### Where the cover comes from

1. The app first uses the cover that Windows gets from the player. If the first way of reading it fails, the app tries a second way. If a later read for the same song fails or comes back empty, the cover already received for that song is kept.
2. If Windows still has no usable cover about **3 seconds** after the song starts, and the online lookup is on, the app searches online:
   1. the **iTunes Search API** (Apple);
   2. if that finds nothing, **MusicBrainz** plus the **Cover Art Archive**.

   Both are free and need no account or API key. The PC needs internet access for this.
3. Before searching, the app removes YouTube-style extras from the search text, such as `(Official Video)`, `(Official Audio)`, `[Lyrics]`, an `Artist - ` prefix, and `VEVO` or `- Topic` at the end of channel names. The song title shown on the screen is not changed.
4. An online result is used only when **both the title and the artist closely match**. Otherwise no online cover is used, and the placeholder is shown.
5. A cover from Windows is always preferred. If Windows delivers its cover later, it replaces an online one.
6. The lookup runs in the background. Results are remembered while the app is running, for up to the last 100 songs. This memory is cleared when the app restarts. Nothing is saved to disk.

Because an online cover arrives a few seconds after the song starts, the screen usually shows the song first and then refreshes again when the cover arrives.

**Default:** the online lookup is **on**.

### Privacy

When Windows provides no cover for a song, the app sends that song's **title and artist** to Apple (iTunes Search), and also to MusicBrainz and the Cover Art Archive if iTunes has no match. Nothing is sent online when Windows provides the cover, or when the online lookup is turned off.

### Turn the online lookup off or back on

The app reads its settings only when it starts, so restart the app after changing them.

1. Open the settings file. In **PowerShell on Windows**:

   ```powershell
   notepad "$env:LOCALAPPDATA\PiNowPlaying\config.ini"
   ```

   Or paste `%LOCALAPPDATA%\PiNowPlaying` into the File Explorer address bar and open `config.ini` with Notepad.

2. Make sure the file contains this section, and set the value to `no`:

   ```
   [artwork]
   online_lookup = no
   ```

   To turn it back on, set `online_lookup = yes`.

3. Save the file and close Notepad. If Notepad offers to save it as a new file, keep the name `config.ini` and the type **All Files**, so it does not become `config.ini.txt`.

4. Restart the app. Double-click **install.bat** in the extracted `windows` folder again: it stops the running app, keeps your `config.ini`, and starts the app again. Signing out of Windows and back in also works, unless the app is switched off.

5. Confirm the setting. In **PowerShell on Windows**:

   ```powershell
   Select-String -Path "$env:LOCALAPPDATA\PiNowPlaying\logs\companion.log" -Pattern "Online cover lookup"
   ```

   After a restart the log contains `Online cover lookup: off` or `Online cover lookup: on`.

---

## 14. Customization

### Pi settings: `/etc/pi-now-playing/config.ini`

1. In the SSH session, open the file:

   ```bash
   sudo nano /etc/pi-now-playing/config.ini
   ```

2. Change the value after the `=` sign.
3. Save and exit: **Ctrl+O**, then **Enter**, then **Ctrl+X**.
4. Restart the display service:

   ```bash
   sudo systemctl restart pi-now-playing
   ```

| Setting | Default | What it does |
|---|---|---|
| `[display] driver` | `epd2in13_V4` | The e-paper driver. Change this if the HAT is not a black/white V4. |
| `[display] rotate` | `0` | `0` or `180`. Use `180` if the image is upside down. |
| `[display] full_refresh_every` | `60` | Full refresh after this many partial refreshes, to clear ghosting. An older config that still says `10` is treated as `60` so the bar does not flash every minute. |
| `[display] placeholder_when_no_artwork` | `yes` | `yes` shows a music-note placeholder when there is no cover; `no` gives the full width to the title and artist. |
| `[display] sleep_when_idle` | `yes` | Puts the panel to sleep while **Waiting for PC** or **Nothing playing** is shown. |
| `[timing] disconnect_seconds` | `45` | Seconds without a message from the PC before showing **Waiting for PC**. |
| `[timing] artwork_wait_seconds` | `1.5` | How long to wait for the cover after a song change. |
| `[progress] layout` | `side` | `side` bar under the artist, `bottom` full-width bar, or `off` for the original layout. |
| `[progress] update_seconds` | `1` | How often the bar may update while playing: `1`, `5`, or `15`. The panel refreshes only when the bar or time text changes. An older config that still says `5` is treated as `1`. |
| `[refresh] full_refresh_minutes` | `15` | Safety full refresh if the same song has played for this many minutes. A new song also does a full refresh. Bar ticks do not cause count-based full refreshes. Other screens still use `[refresh] full_refresh_every`. |
| `[clock] after_seconds` | `120` | Idle seconds before the clock. `0` turns the clock off. |
| `[clock] style` | `split` | `split` is time and date side by side; `big` is a large centered time. |
| `[clock] format` | `12` | `12` or `24`. |
| `[clock] paused_counts_as_idle` | `yes` | `yes` lets a paused song count toward the clock delay. |

The Windows control window is the usual way to change layout and clock options. Those choices are stored on the Pi in `/var/lib/pi-now-playing/settings.json` and override the matching config values after the first change from Windows. An existing `config.ini` without the new keys still gets the defaults above.

Leave `serial.port` (`/dev/ttyGS0`), `serial.baud` (`115200`), and `library_path` at their defaults. `sim_dir` and `sim_size` are only for testing without a screen.

To list driver names on the Pi, in the SSH session:

```bash
python3 /opt/pi-now-playing/now_playing.py --list-drivers
```

### Windows app

The Windows app has one setting, in `%LOCALAPPDATA%\PiNowPlaying\config.ini`:

| Setting | Default | What it does |
|---|---|---|
| `[artwork] online_lookup` | `yes` | `yes` looks up a cover online when Windows has none; `no` turns that off. Restart the app after changing it. |
| `[time] send_time` | `yes` | `yes` sends the PC clock to the Pi for the idle clock. |
| `[display] layout` | `side` | Now-playing layout. The control window writes this. |
| `[display] clock_after` | `120` | Seconds before the idle clock, or `0` for off. |
| `[display] clock_style` | `split` | `split` or `big`. |
| `[display] clock_format` | `12` | `12` or `24`. |
| `[display] paused_idle` | `yes` | Whether a paused song counts toward the clock. |
| `[display] update_seconds` | `1` | Bar update interval: `1`, `5`, or `15`. The control window writes this. |

If the file cannot be read, or the value is not a valid yes/no value (`yes`/`no`, `true`/`false`, `on`/`off`, `1`/`0`), the app logs `Could not read config` and uses the default, which is on.

---

## 15. Updating

### Update the Windows app

1. Download a new ZIP from GitHub with **Code → Download ZIP**.
2. Extract it, replacing or renaming the old extracted folder so you know which copy is current. This guide assumes the new folder is still `C:\Users\alex\Downloads\pi-now-playing-main`.
3. Open the new `windows` folder and double-click **install.bat**.

The installer keeps your existing `config.ini`, replaces the program files, recreates the shortcuts, switches the app ON, and starts it.

### Update the Pi software

1. Extract the new ZIP on Windows.
2. Copy the new `pi` folder. In **PowerShell on Windows**:

   ```powershell
   scp -r "$HOME\Downloads\pi-now-playing-main\pi" alex@pinowplaying.local:~/
   ```

3. Reconnect if needed. In **PowerShell on Windows**:

   ```powershell
   ssh alex@pinowplaying.local
   ```

4. Run the installer again. In the SSH session:

   ```bash
   cd ~/pi
   sudo bash install.sh
   ```

   The installer keeps `/etc/pi-now-playing/config.ini`.

5. If the installer changed boot settings, or this is the first install after a re-flash, reboot. In the SSH session:

   ```bash
   sudo reboot
   ```

---

## 16. Troubleshooting

### Can't connect to the Pi over SSH

Wait a few minutes after first boot.

If PowerShell shows:

```
ssh: connect to host pinowplaying.local port 22: Unknown error
```

Windows could not reach the Pi by that name. Try these steps, in order:

1. Confirm the Pi has had time to finish first boot, and that it joined the **2.4 GHz** Wi-Fi network.
2. Check the hostname and username spelling.
3. Look up the Pi's IP address in the router's list of connected devices, then connect by address. In **PowerShell on Windows**:

   ```powershell
   ssh alex@192.168.1.50
   ```

   Replace `192.168.1.50` with the address your router shows.

4. If Wi-Fi or SSH was not set up in Imager, re-flash the card and fill in the Customisation steps.

### `REMOTE HOST IDENTIFICATION HAS CHANGED`

This often happens after re-flashing the card. Windows still has the old SSH key for `pinowplaying.local`. Remove the old key, then connect again. In **PowerShell on Windows**:

```powershell
ssh-keygen -R pinowplaying.local
ssh alex@pinowplaying.local
```

Type `yes` when SSH asks whether you trust the new key.

If you connect by IP address, remove that address too:

```powershell
ssh-keygen -R 192.168.1.50
ssh alex@192.168.1.50
```

### `scp ... stat local ...: No such file or directory`

`scp` could not find the folder on the Windows PC. Common causes:

- The ZIP was downloaded but not extracted.
- The extracted folder is not named `pi-now-playing-main`.
- The command was run from a different folder than expected, and a relative path was used.

List `Downloads` in **PowerShell on Windows**:

```powershell
Get-ChildItem "$HOME\Downloads"
```

Then copy with the real extracted folder name. For the example names in this guide:

```powershell
scp -r "$HOME\Downloads\pi-now-playing-main\pi" alex@pinowplaying.local:~/
```

### The installer warns that the Waveshare drivers weren't downloaded

The Pi could not reach GitHub. In the SSH session:

```bash
ping -c 3 github.com
```

Fix Wi-Fi, then run the installer again:

```bash
cd ~/pi
sudo bash install.sh
```

### `install.sh` fails with "bad interpreter" or `$'\r'` errors

The script got Windows line endings. The repository is set up to keep `.sh` files as LF, but a careless copy can still change them. Fix them and run the installer again. In the SSH session:

```bash
cd ~/pi
sed -i 's/\r$//' install.sh usb-gadget.sh
sudo bash install.sh
```

### The screen stays blank or shows garbage

1. Check the service log. In the SSH session:

   ```bash
   journalctl -u pi-now-playing -n 50 --no-pager
   ```

2. If the log says the Waveshare driver is missing, re-run the installer while the Pi is online:

   ```bash
   cd ~/pi
   sudo bash install.sh
   ```

3. Confirm the driver matches the HAT label. In the SSH session:

   ```bash
   grep driver /etc/pi-now-playing/config.ini
   ```

   For a V4 black/white HAT this should print `driver = epd2in13_V4`. If it shows something else, open the file, set the matching driver from [Choose the HAT driver](#7-choose-the-hat-driver), save, and restart:

   ```bash
   sudo nano /etc/pi-now-playing/config.ini
   sudo systemctl restart pi-now-playing
   ```

4. Power the Pi off and reseat the HAT on all 40 pins.
5. Check SPI is on. In the SSH session:

   ```bash
   grep spi /boot/firmware/config.txt
   ```

   You should see `dtparam=spi=on`.

### The image is upside down

In the SSH session, set `rotate = 180` in `/etc/pi-now-playing/config.ini`, then:

```bash
sudo systemctl restart pi-now-playing
```

### The screen always says "Waiting for PC"

Work through these checks.

1. Confirm the cable is in the **USB** port (inner), not PWR IN, and that it is a **data** cable. Try another cable.
2. Confirm the Windows app is switched on. Double-click **Pi Now-Playing On-Off** if the last message said it was OFF.
3. Check the gadget on the Pi. In the SSH session:

   ```bash
   systemctl status usb-gadget-now-playing
   ls -l /dev/ttyGS0
   grep dwc2 /boot/firmware/config.txt
   ```

   `config.txt` must contain:

   ```
   dtoverlay=dwc2,dr_mode=peripheral
   ```

   Stock Raspberry Pi OS `config.txt` already has `dtoverlay=dwc2,dr_mode=host` under `[cm5]`. That line is for Compute Module 5 host mode. It does **not** enable gadget mode on a Zero 2 W. An installer that only searched for the text `dwc2` could skip adding the peripheral line, and the screen would stay on **Waiting for PC**. The current `install.sh` looks specifically for `dtoverlay=dwc2,dr_mode=peripheral` and adds that line under `[all]` when it is missing. If the peripheral line is absent, run the installer again and reboot:

   ```bash
   cd ~/pi
   sudo bash install.sh
   sudo reboot
   ```

4. If `/dev/ttyGS0` is missing, in the SSH session:

   ```bash
   sudo systemctl restart usb-gadget-now-playing
   journalctl -u usb-gadget-now-playing -n 30 --no-pager
   ```

5. On Windows, open **Device Manager** and look under **Ports (COM & LPT)** for **USB Serial Device**. If you see an unknown device, try another cable or USB port.
6. Check the Windows log for `Connected to Pi on COMx`. In **PowerShell on Windows**:

   ```powershell
   Get-Content "$env:LOCALAPPDATA\PiNowPlaying\logs\companion.log" -Tail 30
   ```

### Watch the Windows app live

Stop the background copy, then run it in a console from the install folder. In **PowerShell on Windows**:

```powershell
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*-m pinowplaying*' -and $_.ExecutablePath -like '*PiNowPlaying*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
cd "$env:LOCALAPPDATA\PiNowPlaying"
.\venv\Scripts\python.exe -m pinowplaying --console --verbose
```

Add `--port COM7` to try one port first. Press **Ctrl+C** to stop it. The background copy starts again at the next login, unless the app is switched off. You can also start it from the **Pi Now-Playing** shortcut in the Startup folder (`shell:startup` in the Run dialog).

### Watch the Pi live

In the SSH session:

```bash
journalctl -u pi-now-playing -f
```

Press **Ctrl+C** to stop watching.

### Wrong song, missing cover, or wrong source name

- The app reads what Windows reports as playing. If a player does not share its info with Windows, the screen may show **Nothing playing**.
- Some apps or browsers do not provide a cover. If the online lookup is off or finds nothing, the placeholder is shown.
- A browser may briefly send the previous song's cover right after a song change.
- If YouTube or Amazon Music plays in a background browser tab, the *source name* can be wrong. The title, artist, and cover are not affected. The screen does not show the source name.

### Online cover lookup problems

Look at the log first. In **PowerShell on Windows**:

```powershell
Get-Content "$env:LOCALAPPDATA\PiNowPlaying\logs\companion.log" -Tail 40
```

- After the app starts, the log has `Online cover lookup: on` or `Online cover lookup: off`.
- Successful lookups log `Online cover (iTunes)` or `Online cover (MusicBrainz/CAA)`. Misses log `Online cover: no confident match`. Failures log `iTunes cover lookup failed` or `MusicBrainz cover lookup failed`.
- No online cover is expected when the title and artist do not closely match, when there is no artist and the title is not in `Artist - Song` form, or for YouTube videos that are not songs.
- Lookups fail if the PC is offline, or if the services are slow. MusicBrainz sometimes answers `503 Service Temporarily Unavailable`. Each web request gives up after 15 seconds.
- A different release of the same song can have different artwork.
- Online covers are requested about 3 seconds after a song change, so the song may show without its cover for a few seconds first.

### install.bat says Python 3.11 or newer was not found

Install Python from python.org with **Add python.exe to PATH** ticked, close the window, and run `install.bat` again.

---

## 17. Uninstalling

### Windows app

1. Open the extracted `windows` folder and double-click **uninstall.bat**.
2. It stops the app, removes the **Pi Now-Playing** Startup shortcut and the **Pi Now-Playing On-Off** shortcuts from the Desktop and Start menu, and deletes `%LOCALAPPDATA%\PiNowPlaying`. That includes the app, its private Python environment, `config.ini`, the off-state file, and the logs.
3. To confirm the folder is gone, in **PowerShell on Windows**:

   ```powershell
   Test-Path "$env:LOCALAPPDATA\PiNowPlaying"
   ```

   `False` means it was removed.

4. Python itself stays installed. Remove it from **Settings → Apps** if you do not need it.

If you pinned **Pi Now-Playing On-Off** to the taskbar, unpin it after uninstall: right-click the taskbar icon and choose **Unpin from taskbar**.

### Pi software

There is no uninstall script for the Pi. Remove it by hand over SSH.

1. Stop and disable the services:

   ```bash
   sudo systemctl disable --now pi-now-playing.service usb-gadget-now-playing.service
   ```

2. Remove the program files, settings, and service files:

   ```bash
   sudo rm -f /etc/systemd/system/pi-now-playing.service /etc/systemd/system/usb-gadget-now-playing.service
   sudo rm -rf /opt/pi-now-playing /etc/pi-now-playing
   sudo rm -f /etc/modules-load.d/pi-now-playing.conf
   sudo systemctl unmask serial-getty@ttyGS0.service
   sudo systemctl daemon-reload
   ```

3. Undo the boot configuration changes. The installer saved the original file as `config.txt.pi-now-playing.bak`. If you have not changed `config.txt` yourself since installing, restore it:

   ```bash
   ls /boot/firmware/config.txt.pi-now-playing.bak
   sudo cp /boot/firmware/config.txt.pi-now-playing.bak /boot/firmware/config.txt
   ```

   If you have changed `config.txt` since, open it and delete only the lines the installer added:

   ```bash
   sudo nano /boot/firmware/config.txt
   ```

   The added lines look like this:

   ```
   # pi-now-playing: SPI for the e-paper HAT
   dtparam=spi=on
   [all]
   # pi-now-playing: USB gadget mode on the USB data port
   dtoverlay=dwc2,dr_mode=peripheral
   ```

   Do not delete `dtparam=spi=on` if something else on the Pi needs SPI. If the installer also changed `cmdline.txt`, a backup `cmdline.txt.pi-now-playing.bak` exists next to it.

4. Optionally remove the copied folder from the home directory:

   ```bash
   rm -rf ~/pi
   ```

5. Reboot:

   ```bash
   sudo reboot
   ```

The packages the installer added are left in place.
