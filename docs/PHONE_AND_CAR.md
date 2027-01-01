# Phone control and car Bluetooth

This guide is for using the Pi from a phone, and for playing a phone through the car stereo. It assumes the Pi software from [SETUP.md](../SETUP.md) is already installed and you can SSH to the Pi.

The examples use username `alex` and hostname `pinowplaying`. Replace `alex` with your Pi username.

## What you need

For the phone control page:

- The Pi on the same Wi-Fi as the phone. In the car, that Wi-Fi is the phone's hotspot.
- A phone browser.

For car Bluetooth audio:

- A USB audio adapter with a 3.5 mm headphone jack. The Pi Zero 2 W has no headphone jack of its own.
- A micro-USB OTG adapter. The Pi's **USB** port is micro-USB, and most USB audio adapters have a full-size USB-A plug.
- A 3.5 mm AUX cable, male to male.
- A car USB power source that can power the Pi. A weak charger can make the Pi reboot.

### Which Pi port is which

The Pi Zero 2 W has two micro-USB ports:

- **PWR IN** is the outer port, nearer the end of the board. It only supplies power.
- **USB** is the inner port, nearer the middle of the board. It carries data and can also power the Pi.

For car use, plug the OTG adapter and USB audio adapter into **USB**. Power the Pi from **PWR IN**, or from the USB port if your power cable is plugged in there and the audio adapter is on a powered hub. Do not plug the audio adapter into **PWR IN**.

## Install this update

Do this from the PC, with the Pi on your home Wi-Fi.

1. Download or copy the updated `pi` folder to the PC.
2. In **PowerShell on Windows**, copy it to the Pi:

   ```powershell
   scp -r "$HOME\Downloads\pi-now-playing-main\pi" alex@pinowplaying.local:~/
   ```

3. Connect:

   ```powershell
   ssh alex@pinowplaying.local
   ```

4. In the SSH session, install the update and the Bluetooth packages:

   ```bash
   cd ~/pi
   sudo ENABLE_BLUETOOTH=1 ./install.sh
   ```

   `ENABLE_BLUETOOTH=1` installs BlueZ, bluez-alsa, and rfkill if needed, and sets the Bluetooth pairing options. Running the same command again is safe.

5. Turn the Bluetooth receiver on from the phone page, or set this in `/etc/pi-now-playing/config.ini`:

   ```ini
   [bluetooth]
   enabled = yes
   ```

   Then restart the display service:

   ```bash
   sudo systemctl restart pi-now-playing
   ```

## iPhone Personal Hotspot

The Pi Zero 2 W only joins **2.4 GHz** Wi-Fi. An iPhone hotspot is often 5 GHz unless compatibility mode is on.

1. On the iPhone, open **Settings > Personal Hotspot**.
2. Turn on **Allow Others to Join**.
3. Turn on **Maximize Compatibility**.
4. Note the hotspot name. It is the iPhone name, shown at the top of that screen, and the Wi-Fi password under **Wi-Fi Password**. The name must match exactly, including spaces and apostrophes.

### Save the hotspot on the Pi

SSH to the Pi while it is still on home Wi-Fi.

The menu way:

```bash
sudo nmtui
```

Choose **Edit a connection**, then **Add**, then **Wi-Fi**. Set the profile name to `iphone-hotspot`, the SSID to the exact hotspot name, security to WPA2 Personal, and the password. Turn on **Automatically connect**. Save and quit.

The one-line way, in the SSH session:

```bash
sudo nmcli connection add type wifi con-name iphone-hotspot ssid 'Alex iPhone' wifi-sec.key-mgmt wpa-psk wifi-sec.psk 'hotspot-password' connection.autoconnect yes
```

Replace `Alex iPhone` and `hotspot-password` with the real name and password. Do not leave those placeholder words in the command.

If the name or password was wrong, list connections and delete the bad one:

```bash
nmcli -f NAME,UUID,TYPE connection show
sudo nmcli connection delete uuid THE-UUID-HERE
```

Then add it again.

To switch to the hotspot now, with the hotspot turned on:

```bash
sudo nmcli connection up iphone-hotspot
```

SSH will drop when the Pi leaves home Wi-Fi. Join the same hotspot on a laptop, or use the IP shown on the e-paper.

### Home Wi-Fi and hotspot priority

The Pi joins a saved network that is in range. If both home Wi-Fi and the hotspot are saved, it may stay on home Wi-Fi while you are still at home. In the car, home Wi-Fi is out of range, so the hotspot is the one that connects. Give the hotspot a higher autoconnect priority if you want it preferred whenever it is on:

```bash
sudo nmcli connection modify iphone-hotspot connection.autoconnect-priority 10
```

### Android hotspot

Turn on the Android hotspot and use the network name and password shown on that screen. Prefer the 2.4 GHz band if the phone offers a band choice. Save it on the Pi with the same `nmtui` or `nmcli` steps, using the Android hotspot name and password.

## Open the control page

1. Wait for the Pi to boot. The e-paper shows the IP address for about 10 seconds.
2. On the phone, open the browser and type the address yourself, including `http://`:

   ```text
   http://pinowplaying.local
   ```

   If that name does not open, type the IP from the screen, for example `http://192.168.1.42`. If the page was started on port 8080, add `:8080`.

3. The page has no PIN. Anyone on the same network can open it.
4. To keep it on the Home Screen:
   - iPhone: Safari, Share, **Add to Home Screen**.
   - Android: Chrome, menu, **Add to Home screen**.

Changes apply immediately and are saved on the Pi.

## Pair the phone

The Pi advertises itself as **Pi Now-Playing**. Pairing needs no PIN. The Pi accepts the audio connection and remembers the phone.

### iPhone

1. Turn on the Bluetooth receiver.
2. On the iPhone, open **Settings > Bluetooth**.
3. Tap **Pi Now-Playing**.
4. If the iPhone shows a code, wait. The Pi accepts Just Works pairing. You should not need to type a code.
5. Play a song. Audio goes to the USB adapter, and the e-paper shows the song when no PC is connected.

### Android

1. Open **Settings > Connected devices > Pair new device**.
2. Tap **Pi Now-Playing**.
3. Accept the pairing prompt if the phone shows one.
4. Play a song.

### What works without a hotspot

Bluetooth alone can show the song title, artist, and progress bar, and it can play audio through the AUX cable. The phone sends that song information over Bluetooth.

### What needs the hotspot

Covers, lyrics, the control page, and a trusted clock need the Pi to be online. In the car, turn on the hotspot with Maximize Compatibility, and keep the Pi joined to it. The Zero 2 W shares one radio for Wi-Fi and Bluetooth, so cover and lyric lookups can briefly disturb Bluetooth audio. With no internet, the screen shows the song text only.

A connected Windows PC always wins over Bluetooth. Unplug the PC from the Pi when you want the phone to drive the display.

## Car install tips

- The Pi takes about 30 seconds to boot and show the IP or the waiting screen.
- A read-only SD card setup is safer in a car, because power is cut when the car turns off. Do that only after the hotspot and Bluetooth settings are saved.
- The e-paper panel is rated for about 0-50 °C. Do not leave the Pi in a closed car in summer sun or in freezing weather.
- Keep the USB audio adapter and cables from blocking the car controls.
- If the Windows PC is plugged into the Pi, the PC display wins and the phone song is not shown.

## Troubleshooting

### The service crash-loops with DuplicateSectionError

The log says `section 'display' already exists`. An older update appended a second `[display]` section. Copy the new `pi` folder to the Pi, then repair the file with this merge one-liner in the SSH session:

```bash
sudo python3 -c 'import sys; sys.path.insert(0, "/home/alex/pi"); from settings import merge_config; merge_config("/home/alex/pi/config.ini", "/etc/pi-now-playing/config.ini")'
sudo systemctl restart pi-now-playing
```

Replace `/home/alex/pi` with the folder you copied. Re-running `sudo ENABLE_BLUETOOTH=1 ./install.sh` from that folder does the same merge.

### bluetoothctl show says Powered: no

The adapter is blocked or was never powered. In the SSH session:

```bash
sudo /usr/sbin/rfkill unblock bluetooth
sudo bluetoothctl power on
sudo bluetoothctl discoverable-timeout 0
sudo bluetoothctl discoverable on
sudo bluetoothctl pairable on
bluetoothctl show
```

`Powered`, `Discoverable`, and `Pairable` should all say `yes`. `rfkill` lives in `/usr/sbin`, which is why plain `rfkill` may say command not found.

### iPhone pairing fails with status 0x05

The iPhone shows a code, then **Pairing unsuccessful**. The automatic agent should handle this after the Bluetooth install. If it still fails, use these `bluetoothctl` commands as a fallback. Start `bluetoothctl`, then type **one line at a time** and press Enter after each line:

```text
power on
agent NoInputNoOutput
default-agent
pairable on
discoverable on
```

On the iPhone, tap **Pi Now-Playing**. When `bluetoothctl` asks `Authorize service` for an audio connection, type:

```text
yes
```

Then trust the phone, using the MAC address `bluetoothctl` printed:

```text
trust AA:BB:CC:DD:EE:FF
```

Replace `AA:BB:CC:DD:EE:FF` with the phone's address. Type `quit` to leave `bluetoothctl`.

Also check `/etc/bluetooth/main.conf` contains this under `[General]`:

```ini
JustWorksRepairing = always
```

If you add it by hand, restart Bluetooth:

```bash
sudo systemctl restart bluetooth
```

### The song does not show

- Unplug the Windows PC from the Pi. The PC source wins while it is connected.
- After a service restart, reconnect the phone: turn Bluetooth off and on, or tap **Pi Now-Playing** again.
- Confirm the receiver is on and the phone is connected.
- Play audio from the phone. Some apps publish the title only after playback starts.

### The control page does not load

- The phone and the Pi must be on the same network. On the road, that means the hotspot, with Maximize Compatibility on.
- Type `http://` explicitly. `https://` will not work.
- Try the IP address shown on the e-paper at boot.
- If the name fails and the IP works, the phone could not resolve `pinowplaying.local`. Use the IP.

### The PC companion is not running

On Windows, open the **Pi Now-Playing On-Off** shortcut and turn the companion on. The Pi can show Bluetooth songs with the PC unplugged, but PC playback needs the companion running.
