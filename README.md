# kreo-linux

Unofficial Linux tools for the **Kreo Hawk Pro** mouse: **2.4GHz dongle, USB cable
and Bluetooth**. The official Kreo Kontrol app has no native Linux support, so the
protocol was reverse-engineered by observing HID traffic, with no vendor code used.

> ⚠️ Not affiliated with or endorsed by Kreo. Use at your own risk.

## Features
- **`kreo-tray`**: KDE/Qt tray app for DPI stages, polling rate, lighting, stage colours
  and sensor settings, with live battery and status
  - Hotplug: survives unplugging, sleeping and reconnecting
  - Follows the mouse between modes automatically (**cable > Bluetooth > dongle**)
    and tells you when it switches
  - Charging indicator (animated battery badge) on the cable
  - Notifications for stage, polling, lighting and low-battery changes
- **`kreo`**: CLI for everything the tray does
- **`kreolib.py`**: the protocol library both are built on
- `kreo-mon`: live terminal monitor of the mouse's status reports
- Research tools: `kreo-probe.py` (read-only device discovery), `sensor-test.py`,
  `dpi-meter.py`, `KreoSpy.js` (WebHID sniffer, paste into DevTools)

## Supported modes
| Mode | USB ID | Config | Notes |
|---|---|---|---|
| 2.4GHz dongle | `04f3:026f` | ✅ | up to 1000 Hz |
| USB cable | `04f3:026e` | ✅ | wins over the dongle while plugged in; shows charging |
| Bluetooth (BLE) | `04f3:026d` | ✅ | runs at 125 Hz; keeps its **own** settings (see below) |

## Install
```
./install.sh
```
Installs to `~/.local` (tray, `kreo`, `kreo-mon`, app-menu entry, autostart) and a udev
rule so you don't need sudo (that part asks for your password). Needs Python 3 and
PySide6 (`sudo pacman -S pyside6` on Arch-based distros). `./uninstall.sh` removes it.

## Usage
```
kreo status                     # mode, battery, stage, polling, light (press the DPI button)
kreo polling 1000               # 1000 | 500 | 250 | 125 Hz
kreo stage 4                    # switch to stage 1-6
kreo dpi 4 2400                 # set stage 4 to 2400 DPI (and activate it)
kreo color 4 7b83ff             # stage colour (hex)
kreo light steady 4 3           # mode [brightness 1-4] [speed 1-3] [fwd|rev]
kreo table                      # show the saved DPI table and colours
kreo sensor motion-sync on      # angle-snap | motion-sync | ripple, on | off
kreo lod 1                      # lift-off distance, 1 or 2 mm
kreo sleep 5                    # sleep after N minutes
kreo sensor                     # show saved sensor settings
```
Don't run `stage`, `dpi` or `color` with sudo: they send your saved table and colours
from `~/.config/kreo/`, and under sudo that may be root's (default) copy.

## Test scorecard
Everything below was tested on real hardware.
| Setting | Status |
|---|---|
| DPI stages, polling, lighting, stage colours | ✅ all three modes |
| Lift-off distance | ✅ verified by measurement (lift leak 25% at 2 mm → 2.5% at 1 mm) |
| Sleep timer | ✅ accepted and applied |
| Angle snap | 🟡 sent exactly like Kontrol and acknowledged; effect not measured |
| Ripple control | 🟡 sent exactly like Kontrol and acknowledged; no measurable difference |
| Motion sync | ➖ sent exactly like Kontrol; can't be measured from raw counts |
| DPI values | 🟡 match Kontrol's own labels; absolute calibration not measured. **Contributions welcome** |

The mouse can't report sensor settings back (Kontrol can't either), so kreo remembers
them in `~/.config/kreo/`.

## Bluetooth notes
- **Separate settings:** on Bluetooth the mouse keeps its own colours, polling, etc. If your
  colours look like the defaults on BT, run one `kreo color` command while on BT: it sends
  all six stage colours.
- **125 Hz:** a polling change is accepted over BT but BLE stays at 125 Hz. Use the dongle
  or cable for 1000 Hz.
- **Status only on a button press:** over BT the mouse doesn't send heartbeats, so the
  tray's menus fill in after your first DPI press.
- **Firmware quirk:** every config write over BT is answered with a GATT error (0x80, the
  kernel reports EIO), yet the command is applied and acknowledged. kreolib ignores that
  error on BT and checks the acknowledgement instead.

## Protocol (short version)
Feature report `0x06`, 32 bytes: `[06][cmd][seq][flag][checksum][payload…]`, padded with `ff`
- checksum = sum of all 32 bytes except itself, `& 0xFF` (never `00`)
- ACK: GET feature `0x06` → `06 01`
- `0x02` DPI table + active stage (two frames) · `0x03` stage colours · `0x04` polling
  · `0x05` lift-off distance · `0x06` lighting · `0x07` sleep · `0x08` sensor flags
- **The firmware reads the whole buffer regardless of the length byte**, so never pad
  with zeros.
- Status: input report `0x04` = `[04][online][stage][interval ms][battery %][charging][light mode]…`
- ⚠️ Never write feature reports `0xBC`–`0xBF`.

## Roadmap
Button mapping + macros ("the Himalaya") · honeycomb colour picker · AUR package ·
libratbag driver (Piper support)

## Thanks
prashanthgit19, whose earlier protocol notes pointed the way.

## License
MIT
