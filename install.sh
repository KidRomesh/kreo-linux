#!/usr/bin/env bash
# kreo-linux installer: installs to ~/.local (only the udev rule needs sudo)
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/.local/share/kreo-linux"
BIN="$HOME/.local/bin"
DESKTOP="$HOME/.local/share/applications/kreo-tray.desktop"

mkdir -p "$APP" "$BIN" "$(dirname "$DESKTOP")" "$HOME/.config/autostart"
cp "$SRC"/kreolib.py "$SRC"/kreo.py "$SRC"/kreo-tray.py "$APP"/
chmod +x "$APP"/kreo.py "$APP"/kreo-tray.py
if [ -f "$SRC/kreo-mon.py" ]; then     # optional terminal monitor, for testing
  cp "$SRC/kreo-mon.py" "$APP"/ && chmod +x "$APP/kreo-mon.py"
  ln -sf "$APP/kreo-mon.py" "$BIN/kreo-mon"
fi
ln -sf "$APP/kreo.py" "$BIN/kreo"
ln -sf "$APP/kreo-tray.py" "$BIN/kreo-tray"

cat > "$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=Kreo Control
Comment=Kreo Hawk Pro mouse settings
Exec=$BIN/kreo-tray
Icon=input-mouse
Categories=Settings;HardwareSettings;
EOF
cp "$DESKTOP" "$HOME/.config/autostart/"

RULES=/etc/udev/rules.d/70-kreo.rules
# Bluetooth (BLE) devices come through uhid, so there are no USB idVendor/idProduct
# attributes to match; the HID device name (bus 0005 = Bluetooth) is used instead.
if ! grep -qsi 026d "$RULES"; then
  echo "Installing udev rule for the dongle, the cable and Bluetooth (needs sudo)..."
  printf '%s\n' \
    'KERNEL=="hidraw*", ATTRS{idVendor}=="04f3", ATTRS{idProduct}=="026f", TAG+="uaccess"' \
    'KERNEL=="hidraw*", ATTRS{idVendor}=="04f3", ATTRS{idProduct}=="026e", TAG+="uaccess"' \
    'KERNEL=="hidraw*", KERNELS=="0005:04F3:026D.*", TAG+="uaccess"' \
    | sudo tee "$RULES" >/dev/null
  sudo udevadm control --reload-rules
  sudo udevadm trigger --subsystem-match=hidraw
  echo "udev rule updated (no replug needed, but replug if the tray can't open the mouse)."
fi

python3 -c "import PySide6" 2>/dev/null || echo "⚠️  PySide6 missing: sudo pacman -S pyside6"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "⚠️  $BIN is not in your PATH" ;; esac
echo "✅ Installed. Open 'Kreo Control' from your app menu, or run: kreo-tray"
