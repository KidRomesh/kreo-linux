# kreo-linux

Unofficial Linux tools for the **Kreo Hawk Pro** mouse (2.4GHz dongle).
The official Kreo Kontrol app has no native Linux support, so the protocol was
reverse-engineered by observing USB HID traffic, with no vendor code used.

> ⚠️ Not affiliated with or endorsed by Kreo. Use at your own risk.

## Features
- `kreo-tray.py`: KDE/Qt tray app: DPI stage, polling, lighting, stage colours, sensor
  settings, live battery and status, hotplug (survives unplug/replug)
- `kreo.py`: CLI for everything the tray does
- `kreolib.py`: the protocol library both are built on
- `dpi-meter.py`: measure raw sensor counts
- `KreoSpy.js`: WebHID sniffer for protocol research (paste into DevTools)

## Setup
Give your user access to the dongle (then replug it):
```
echo 'KERNEL=="hidraw*", ATTRS{idVendor}=="04f3", ATTRS{idProduct}=="026f", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/70-kreo.rules
sudo udevadm control --reload-rules
```

## Usage
```
python kreo.py polling 1000      # 1000 | 500 | 250 | 125 Hz
python kreo.py stage 4           # switch to stage 1-6
python kreo.py dpi 4 2400        # set stage 4 to 2400 DPI (and activate it)
python kreo.py table             # show the saved DPI table
python kreo.py sensor motion-sync on   # angle-snap | motion-sync | ripple, on | off
python kreo.py lod 1             # lift-off distance, 1 or 2 mm
python kreo.py sleep 5           # sleep after N minutes
python kreo.py sensor            # show saved sensor settings
```

## Protocol (short version)
Feature report `0x06`, 32 bytes: `[06][cmd][seq][len][checksum][payload…]`
- checksum = sum of all 32 bytes except itself, `& 0xFF`
- ACK: GET feature `0x06` → `06 01`
- `cmd 0x04`: polling interval. `cmd 0x02`: DPI table + active stage
- `cmd 0x05`: lift-off distance `[01|02]`. `cmd 0x07`: sleep `[minutes][01][00]`
- `cmd 0x08`: sensor `[angle snap][motion sync][ripple]`, all three in every frame
- A stage change = short packet (len 2) + full packet. **The firmware reads the
  whole buffer regardless of the length byte**, so never pad with zeros.

## Roadmap
Wired + Bluetooth modes · DPI calibration · v1.0 · AUR package · libratbag driver (Piper support)

## License
MIT
