#!/usr/bin/env bash
# make-shortcut.sh - run once: adds "Phone Launcher" to your desktop's app menu (opens `phone` in a terminal).
source "$(dirname "$(readlink -f "$0")")/lib.sh"
dir="$HOME/.local/share/applications"; mkdir -p "$dir"
icon="$HASHI_ROOT/scrcpy/scrcpy.png"; [[ -f $icon ]] || icon="phone"
cat >"$dir/hashi-phone.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Phone Launcher
Comment=Open your phone's apps in their own windows (Hashi)
Exec="$HASHI_LINUX/bin/phone"
Icon=$icon
Terminal=true
Categories=Utility;
DESKTOP
update-desktop-database "$dir" >/dev/null 2>&1 || true
echo "Created: Phone Launcher in your app menu ($dir/hashi-phone.desktop)."
