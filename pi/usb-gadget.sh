#!/bin/bash
# Sets up a USB CDC-ACM serial gadget with configfs so the PC sees a COM port.
# The serial device on the Pi is /dev/ttyGS0.
set -euo pipefail

GADGET_NAME="pi-now-playing"
CONFIGFS="/sys/kernel/config"
G="$CONFIGFS/usb_gadget/$GADGET_NAME"

log() { echo "usb-gadget: $*"; }

modprobe libcomposite 2>/dev/null || true
modprobe dwc2 2>/dev/null || true

if [ ! -d "$CONFIGFS/usb_gadget" ]; then
    mount -t configfs none "$CONFIGFS" 2>/dev/null || true
fi

if [ ! -d "$CONFIGFS/usb_gadget" ]; then
    log "configfs usb_gadget is not available"
    exit 1
fi

if [ ! -d "$G" ]; then
    mkdir -p "$G"
    # Linux Foundation composite gadget IDs; Windows 10/11 bind usbser.sys to CDC-ACM.
    echo 0x1d6b > "$G/idVendor"
    echo 0x0104 > "$G/idProduct"
    echo 0x0100 > "$G/bcdDevice"
    echo 0x0200 > "$G/bcdUSB"
    # Interface association descriptor, needed for CDC on Windows.
    echo 0xEF > "$G/bDeviceClass"
    echo 0x02 > "$G/bDeviceSubClass"
    echo 0x01 > "$G/bDeviceProtocol"

    mkdir -p "$G/strings/0x409"
    echo "pi-now-playing-0001" > "$G/strings/0x409/serialnumber"
    echo "Pi Now Playing" > "$G/strings/0x409/manufacturer"
    echo "Pi Now Playing Serial" > "$G/strings/0x409/product"

    mkdir -p "$G/configs/c.1/strings/0x409"
    echo "CDC ACM" > "$G/configs/c.1/strings/0x409/configuration"
    echo 250 > "$G/configs/c.1/MaxPower"
    echo 0x80 > "$G/configs/c.1/bmAttributes"

    mkdir -p "$G/functions/acm.usb0"
    ln -sf "$G/functions/acm.usb0" "$G/configs/c.1/acm.usb0"
fi

# Bind to the USB device controller, waiting for it to appear after boot.
if [ -z "$(cat "$G/UDC" 2>/dev/null || true)" ]; then
    for _ in $(seq 1 30); do
        UDC="$(ls /sys/class/udc 2>/dev/null | head -n 1 || true)"
        if [ -n "$UDC" ]; then
            if echo "$UDC" > "$G/UDC"; then
                log "bound to $UDC"
                exit 0
            fi
        fi
        sleep 1
    done
    log "no USB device controller found; is dtoverlay=dwc2 enabled and the cable in the USB (data) port?"
    exit 1
fi

log "already bound to $(cat "$G/UDC")"
exit 0
