#!/bin/bash
# Install the Pi side of the now-playing display on Raspberry Pi OS.
# Safe to run more than once.
#
#   sudo ./install.sh
#
# Optional environment variables:
#   DRIVER=epd2in13_V3     set the e-paper driver in the config (only on first install
#                          unless FORCE_DRIVER=1)
#   SKIP_APT=1             do not install packages
#   ROOT=/some/dir         install into an alternate root (for testing)
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${ROOT:-}"
APP_DIR="$ROOT/opt/pi-now-playing"
ETC_DIR="$ROOT/etc/pi-now-playing"
UNIT_DIR="$ROOT/etc/systemd/system"
WAVESHARE_REPO="https://github.com/waveshareteam/e-Paper.git"

log() { echo "==> $*"; }

if [ -z "$ROOT" ] && [ "$(id -u)" -ne 0 ]; then
    echo "Please run as root: sudo $0" >&2
    exit 1
fi

# ---------------------------------------------------------------- packages
if [ "${SKIP_APT:-0}" != "1" ] && [ -z "$ROOT" ]; then
    log "Installing packages"
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install -y --no-install-recommends \
        python3 python3-pil python3-numpy python3-spidev python3-gpiozero \
        fonts-dejavu-core git
    # Optional fonts: Noto for wider Unicode, Noto CJK for Japanese/Chinese/Korean titles.
    apt-get install -y --no-install-recommends fonts-noto-core || true
    apt-get install -y --no-install-recommends fonts-noto-cjk || true
    # lgpio is the GPIO backend used by gpiozero on current Raspberry Pi OS.
    apt-get install -y --no-install-recommends python3-lgpio || true
    # Compatibility shim so drivers that import RPi.GPIO work on Bookworm/Trixie.
    apt-get install -y --no-install-recommends python3-rpi-lgpio || true
fi

# Bluetooth receiver packages, only when asked. Safe to re-run.
if [ "${ENABLE_BLUETOOTH:-0}" = "1" ] && [ -z "$ROOT" ]; then
    if [ "${SKIP_APT:-0}" != "1" ]; then
        log "Installing Bluetooth receiver packages"
        apt-get install -y --no-install-recommends bluez bluez-alsa-utils alsa-utils
        if [ ! -x /usr/sbin/rfkill ]; then
            apt-get install -y --no-install-recommends rfkill
        fi
    fi
    if [ -f /etc/bluetooth/main.conf ]; then
        python3 - <<'PY'
from pathlib import Path
path = Path("/etc/bluetooth/main.conf")
text = path.read_text(encoding="utf-8")
wanted = {
    "AutoEnable": "true",
    "JustWorksRepairing": "always",
    "Class": "0x200414",
    "DiscoverableTimeout": "0",
    "PairableTimeout": "0",
}
lines = text.splitlines()
if not any(line.strip() == "[General]" for line in lines):
    lines = ["[General]"] + lines
out = []
section = ""
seen = set()
for line in lines:
    stripped = line.strip()
    if stripped.startswith("[") and stripped.endswith("]"):
        if section == "General":
            for key, value in wanted.items():
                if key not in seen:
                    out.append("%s = %s" % (key, value))
                    seen.add(key)
        section = stripped[1:-1].strip()
        out.append(line)
        continue
    key = stripped.lstrip("#").split("=", 1)[0].strip() if "=" in stripped else ""
    if section == "General" and key in wanted:
        if key not in seen:
            out.append("%s = %s" % (key, wanted[key]))
            seen.add(key)
        continue
    if key == "AutoEnable":
        out.append("AutoEnable=true")
        continue
    out.append(line)
if section == "General":
    for key, value in wanted.items():
        if key not in seen:
            out.append("%s = %s" % (key, value))
path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
PY
        systemctl restart bluetooth || true
        log "Bluetooth main.conf updated for pairing"
    fi
fi

# ---------------------------------------------------------------- files
log "Installing application to $APP_DIR"
mkdir -p "$APP_DIR" "$ETC_DIR" "$UNIT_DIR"
install -m 0644 "$SRC_DIR/now_playing.py" "$SRC_DIR/protocol.py" "$SRC_DIR/renderer.py" \
    "$SRC_DIR/display.py" "$SRC_DIR/preview.py" "$SRC_DIR/progress.py" "$SRC_DIR/clock.py" \
    "$SRC_DIR/settings.py" "$SRC_DIR/web.py" "$SRC_DIR/bluetooth.py" \
    "$SRC_DIR/coverlookup.py" "$SRC_DIR/lyrics.py" "$APP_DIR/"
mkdir -p "$ROOT/var/lib/pi-now-playing"
install -m 0755 "$SRC_DIR/usb-gadget.sh" "$APP_DIR/usb-gadget.sh"
install -m 0644 "$SRC_DIR/pi-now-playing.service" "$UNIT_DIR/pi-now-playing.service"
install -m 0644 "$SRC_DIR/usb-gadget-now-playing.service" "$UNIT_DIR/usb-gadget-now-playing.service"

if [ ! -f "$ETC_DIR/config.ini" ]; then
    install -m 0644 "$SRC_DIR/config.ini" "$ETC_DIR/config.ini"
    log "Created $ETC_DIR/config.ini"
else
    log "Keeping existing $ETC_DIR/config.ini"
    PYTHONPATH="$SRC_DIR" python3 -c 'from settings import merge_config; import sys; merge_config(sys.argv[1], sys.argv[2])' \
        "$SRC_DIR/config.ini" "$ETC_DIR/config.ini"
    log "Merged missing keys into $ETC_DIR/config.ini"
fi
if [ -n "${DRIVER:-}" ]; then
    if [ ! -f "$ETC_DIR/.driver-set" ] || [ "${FORCE_DRIVER:-0}" = "1" ]; then
        sed -i -E "s/^driver\s*=.*/driver = ${DRIVER}/" "$ETC_DIR/config.ini"
        touch "$ETC_DIR/.driver-set"
        log "Display driver set to $DRIVER"
    fi
fi

# ---------------------------------------------------------------- Waveshare driver
log "Installing Waveshare e-Paper Python drivers"
mkdir -p "$APP_DIR/vendor"
TMP_CLONE="$(mktemp -d)"
if git clone --depth 1 --filter=blob:none --sparse "$WAVESHARE_REPO" "$TMP_CLONE/e-Paper" >/dev/null 2>&1; then
    git -C "$TMP_CLONE/e-Paper" sparse-checkout set RaspberryPi_JetsonNano/python/lib/waveshare_epd >/dev/null 2>&1 || true
    if [ -d "$TMP_CLONE/e-Paper/RaspberryPi_JetsonNano/python/lib/waveshare_epd" ]; then
        rm -rf "$APP_DIR/vendor/waveshare_epd"
        cp -r "$TMP_CLONE/e-Paper/RaspberryPi_JetsonNano/python/lib/waveshare_epd" "$APP_DIR/vendor/"
        log "Waveshare drivers installed"
    fi
else
    log "WARNING: could not download Waveshare drivers (no network?). Re-run install.sh when online."
fi
rm -rf "$TMP_CLONE"
if [ ! -d "$APP_DIR/vendor/waveshare_epd" ]; then
    if [ -d "$SRC_DIR/vendor/waveshare_epd" ]; then
        cp -r "$SRC_DIR/vendor/waveshare_epd" "$APP_DIR/vendor/"
    else
        log "WARNING: waveshare_epd is not installed; the display will not work until it is."
    fi
fi

# ---------------------------------------------------------------- boot config
find_boot_file() {
    local name="$1"
    if [ -n "$ROOT" ]; then
        if [ -f "$ROOT/boot/firmware/$name" ]; then echo "$ROOT/boot/firmware/$name"; return; fi
        echo "$ROOT/boot/$name"; return
    fi
    if [ -f "/boot/firmware/$name" ]; then echo "/boot/firmware/$name"; else echo "/boot/$name"; fi
}

CONFIG_TXT="$(find_boot_file config.txt)"
CMDLINE_TXT="$(find_boot_file cmdline.txt)"

if [ -f "$CONFIG_TXT" ]; then
    cp -n "$CONFIG_TXT" "$CONFIG_TXT.pi-now-playing.bak" || true
    if ! grep -qE '^\s*dtparam=spi=on' "$CONFIG_TXT"; then
        printf '\n# pi-now-playing: SPI for the e-paper HAT\ndtparam=spi=on\n' >> "$CONFIG_TXT"
        log "Enabled SPI in $CONFIG_TXT"
    fi
    # Stock config.txt has dtoverlay=dwc2,dr_mode=host under [cm5], which does not
    # apply to other boards, so only look for a peripheral-mode line.
    if ! grep -qE '^\s*dtoverlay=dwc2,dr_mode=peripheral' "$CONFIG_TXT"; then
        printf '\n[all]\n# pi-now-playing: USB gadget mode on the USB data port\ndtoverlay=dwc2,dr_mode=peripheral\n' >> "$CONFIG_TXT"
        log "Enabled dwc2 USB gadget overlay in $CONFIG_TXT"
    fi
else
    log "WARNING: $CONFIG_TXT not found; enable SPI and dtoverlay=dwc2 manually."
fi

# Load the gadget modules at boot (configfs needs libcomposite).
mkdir -p "$ROOT/etc/modules-load.d"
printf 'dwc2\nlibcomposite\n' > "$ROOT/etc/modules-load.d/pi-now-playing.conf"

# Make sure no serial console or login prompt uses the gadget serial port.
if [ -f "$CMDLINE_TXT" ]; then
    if grep -q 'console=ttyGS0' "$CMDLINE_TXT"; then
        cp -n "$CMDLINE_TXT" "$CMDLINE_TXT.pi-now-playing.bak" || true
        sed -i -E 's/console=ttyGS0,[0-9]+ ?//g; s/console=ttyGS0 ?//g' "$CMDLINE_TXT"
        log "Removed console=ttyGS0 from $CMDLINE_TXT"
    fi
fi

if [ -z "$ROOT" ] && command -v systemctl >/dev/null 2>&1; then
    systemctl mask serial-getty@ttyGS0.service >/dev/null 2>&1 || true
    systemctl stop serial-getty@ttyGS0.service >/dev/null 2>&1 || true
    systemctl daemon-reload
    systemctl enable usb-gadget-now-playing.service pi-now-playing.service
    systemctl restart usb-gadget-now-playing.service || log "USB gadget will be set up after reboot"
    systemctl restart pi-now-playing.service || true
fi

log "Done. If this is the first install, reboot so the USB gadget overlay loads: sudo reboot"
log "Then check: systemctl status pi-now-playing && ls -l /dev/ttyGS0"
