#!/usr/bin/env bash
rm -rf "$HOME/.local/share/kreo-linux" "$HOME/.local/bin/kreo" "$HOME/.local/bin/kreo-tray" "$HOME/.local/bin/kreo-mon" \
       "$HOME/.local/share/applications/kreo-tray.desktop" "$HOME/.config/autostart/kreo-tray.desktop"
echo "✅ Removed. (udev rule kept; remove it with: sudo rm /etc/udev/rules.d/70-kreo.rules)"
