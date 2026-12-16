#!/usr/bin/env bash
# setup.sh - one-time install on Linux (tested on Fedora). Safe to run again.
#   - downloads the pinned scrcpy release into ../scrcpy and checks its SHA-256 (refuses a mismatch)
#   - creates your editable aliases.txt / bookmarks.csv / categories.csv from the *.example files
#   - links the commands (droid, phone, connect, ...) into ~/.local/bin so they work from any terminal
#   - tells you which Fedora packages are still missing
#   setup.sh --force   reinstalls scrcpy
set -euo pipefail
source "$(dirname "$(readlink -f "$0")")/lib.sh"

SCRCPY_VERSION="5.1"
SCRCPY_SHA256="2baf9aa7ce484f23fea9acde48dc9d339a271c04ba36df301a6741ffa96e769e"   # scrcpy-linux-x86_64-v5.1.tar.gz
URL="https://github.com/Genymobile/scrcpy/releases/download/v$SCRCPY_VERSION/scrcpy-linux-x86_64-v$SCRCPY_VERSION.tar.gz"
DEST="$HASHI_ROOT/scrcpy"

if [[ $(uname -m) != x86_64 ]]; then
  echo "The scrcpy Linux release is x86_64 only. Install scrcpy another way and put it at $DEST/scrcpy." >&2
  exit 1
fi

if [[ -x $DEST/scrcpy && ${1:-} != --force ]]; then
  echo "scrcpy already installed: $("$DEST/scrcpy" --version 2>/dev/null | head -n1)"
else
  tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
  echo "Downloading scrcpy $SCRCPY_VERSION ..."
  curl -fsSL -o "$tmp/scrcpy.tar.gz" "$URL"
  got=$(sha256sum "$tmp/scrcpy.tar.gz" | cut -d' ' -f1)
  if [[ $got != "$SCRCPY_SHA256" ]]; then
    echo "SHA-256 mismatch - refusing to install. Expected $SCRCPY_SHA256, got $got" >&2
    exit 1
  fi
  mkdir -p "$tmp/x"
  tar -xzf "$tmp/scrcpy.tar.gz" -C "$tmp/x"
  rm -rf "$DEST"; mkdir -p "$DEST"
  cp -a "$tmp"/x/scrcpy-linux-*/. "$DEST/"     # flatten the versioned top folder
  echo "Installed: $("$DEST/scrcpy" --version 2>/dev/null | head -n1)"
fi

# data files from the examples (never overwrites yours)
python3 "$HASHI_LINUX/hashi.py" db-age >/dev/null

# commands on PATH
BIN="$HOME/.local/bin"; mkdir -p "$BIN"
for f in "$HASHI_LINUX"/bin/*; do
  n=${f##*/}; link="$BIN/$n"
  if [[ -L $link && $(readlink -f "$link") == "$(readlink -f "$f")" ]]; then continue; fi
  if [[ -e $link || -L $link ]]; then echo "  skipped $n: $link already exists (not Hashi's)"; continue; fi
  other=$(command -v "$n" 2>/dev/null || true)
  [[ -n $other ]] && echo "  note: '$n' also exists at $other; ~/.local/bin usually comes first on PATH"
  ln -s "$f" "$link" && echo "  linked $n"
done
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Add $BIN to your PATH (Fedora does this by default after a re-login)." ;; esac

missing=()
command -v adb  >/dev/null || missing+=(android-tools)
command -v fzf  >/dev/null || missing+=(fzf)
command -v python3 >/dev/null || missing+=(python3)
command -v wl-copy >/dev/null || command -v xclip >/dev/null || missing+=(wl-clipboard)
echo
if (( ${#missing[@]} )); then
  echo "Still needed:  sudo dnf install ${missing[*]}"
  [[ " ${missing[*]} " == *" android-tools "* ]] && echo "  (without android-tools, the adb bundled with scrcpy is used - that works too)"
fi
echo "Next: pair (first time), then:  droid settings   or   phone"
echo "Optional: linux/make-shortcut.sh adds a 'Phone Launcher' entry to your app menu."
