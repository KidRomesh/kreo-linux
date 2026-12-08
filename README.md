# kreo-linux

Unofficial Linux tools for the **Kreo Hawk Pro** mouse (2.4GHz dongle).
The official Kreo Kontrol app has no native Linux support, so the protocol was
reverse-engineered by observing USB HID traffic, with no vendor code used.

> ⚠️ Not affiliated with or endorsed by Kreo. Use at your own risk.

## Features
- `kreo.py`: CLI to set polling rate, switch DPI stages, and edit DPI values
- `kreo-mon.py`: live monitor for DPI stage, polling and battery, with desktop notifications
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
python kreo-mon.py               # live status monitor
```

## Protocol (short version)
Feature report `0x06`, 32 bytes: `[06][cmd][seq][len][checksum][payload…]`
- checksum = sum of all 32 bytes except itself, `& 0xFF`
- ACK: GET feature `0x06` → `06 01`
- `cmd 0x04`: polling interval. `cmd 0x02`: DPI table + active stage
- A stage change = short packet (len 2) + full packet. **The firmware reads the
  whole buffer regardless of the length byte**, so never pad with zeros.

## Roadmap
RGB control · tray app · AUR package · libratbag driver (Piper support)

## License
MIT
