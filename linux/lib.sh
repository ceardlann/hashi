# lib.sh - shared helpers for the Linux scripts. Sourced, never run.
# Paths come from this file's location (symlinks in ~/.local/bin are followed), never hard-coded.

HASHI_LINUX="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
HASHI_ROOT="$(dirname "$HASHI_LINUX")"
HASHI_SCRCPY="$HASHI_ROOT/scrcpy/scrcpy"
# One adb for everything: two different adb builds keep killing each other's server.
# Prefer the system one (dnf install android-tools), else the one bundled with scrcpy.
if command -v adb >/dev/null 2>&1; then HASHI_ADB="$(command -v adb)"; else HASHI_ADB="$HASHI_ROOT/scrcpy/adb"; fi
export HASHI_ROOT HASHI_SCRCPY HASHI_ADB
export ADB="$HASHI_ADB"   # scrcpy reads $ADB to pick which adb it uses

hashi_py() { python3 "$HASHI_LINUX/hashi.py" "$@"; }
hashi_adb() { if [[ -n ${ANDROID_SERIAL:-} ]]; then "$HASHI_ADB" -s "$ANDROID_SERIAL" "$@"; else "$HASHI_ADB" "$@"; fi; }

hashi_need_adb() {
  [[ -x $HASHI_ADB ]] && return 0
  echo "adb not found. Run:  sudo dnf install android-tools   (or run linux/setup.sh)" >&2
  return 1
}
hashi_need_scrcpy() {
  [[ -x $HASHI_SCRCPY ]] && return 0
  echo "scrcpy not found in $HASHI_ROOT/scrcpy - run linux/setup.sh first." >&2
  return 1
}

# Pick ONE serial. The phone can show up twice (IP:port and its mDNS name): prefer the mDNS name,
# which survives the port changing after reboots.
hashi_pick() {
  local ser="" s st
  while read -r s st _; do
    [[ $st == device ]] || continue
    [[ -z $ser ]] && ser=$s
    [[ $s == *_adb-tls-connect* ]] && ser=$s
  done < <("$HASHI_ADB" devices 2>/dev/null | tail -n +2)
  printf '%s' "$ser"
}

# Finds the phone and exports ANDROID_SERIAL.
# Order: already connected (USB, Wi-Fi or Tailscale) > mDNS discovery on the LAN > last address > ask.
# Messages go to stderr so callers can hide stdout and still see prompts.
hashi_connect() {
  hashi_need_adb || return 1
  local last="$HASHI_ROOT/last-phone.txt" ser addr conn=""
  ser=$(hashi_pick)
  if [[ -z $ser ]]; then
    echo "Looking for your phone on the network..." >&2
    while read -r addr; do
      [[ -n $addr ]] || continue
      "$HASHI_ADB" connect "$addr" >/dev/null 2>&1 && echo "$addr" >"$last"
    done < <("$HASHI_ADB" mdns services 2>/dev/null | awk '/_adb-tls-connect/ {print $3}')
    ser=$(hashi_pick)
  fi
  if [[ -z $ser && -s $last ]]; then
    addr=$(head -n1 "$last")
    echo "Trying last address $addr ..." >&2
    "$HASHI_ADB" connect "$addr" >/dev/null 2>&1
    ser=$(hashi_pick)
  fi
  if [[ -z $ser ]] && { : </dev/tty; } 2>/dev/null; then
    echo "Phone not found. On the phone: Developer options > Wireless debugging > IP address & Port." >&2
    read -r -p "Type that IP:port (blank = give up): " conn </dev/tty >&2
    if [[ -n $conn ]]; then
      "$HASHI_ADB" connect "$conn" >/dev/null 2>&1
      ser=$(hashi_pick)
    fi
  fi
  if [[ -z $ser ]]; then
    echo "No phone connected. Check Wireless debugging is ON (or USB is plugged in), then run connect again." >&2
    unset ANDROID_SERIAL
    return 1
  fi
  # Remember an IP:port that works (e.g. a Tailscale address, which mDNS can't find).
  [[ $ser =~ ^[0-9.]+:[0-9]+$ ]] && echo "$ser" >"$last"
  export ANDROID_SERIAL="$ser"
  [[ ${1:-} == quiet ]] || echo "Using device: $ser"
  return 0
}

# hashi_open_window TITLE PKG INTENT FALLBACK_PKG SHAPE_ARG AUDIO_ARG
# Opens a scrcpy window on a new virtual display. With INTENT, opens that Android screen in it.
# Prints one line saying what happened. Extra scrcpy flags: DROID_OPTS="..."
hashi_open_window() {
  local title=$1 pkg=$2 intent=$3 fallback=$4 shape=${5:---new-display} audio=${6-}
  hashi_adb shell 'input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard' >/dev/null 2>&1
  local dir="$HASHI_ROOT/logs" log t i id="" out
  mkdir -p "$dir"
  ls -1t "$dir"/scrcpy-*.log 2>/dev/null | tail -n +13 | xargs -r rm -f --
  log="$dir/scrcpy-$(date +%Y%m%d-%H%M%S-%3N).log"
  t=$(tr -cd '[:alnum:] ._()-' <<<"$title"); [[ -n $t ]] || t=phone
  local args=(-s "$ANDROID_SERIAL" "$shape" -x --keep-active --hwdec=disabled -b16M --window-title="$t")
  [[ -n $audio ]] && args+=("$audio")
  [[ -n $pkg && -z $intent ]] && args+=(--start-app="$pkg")
  # shellcheck disable=SC2206  # DROID_OPTS is meant to split into words
  args+=(${DROID_OPTS:-})
  setsid -f "$HASHI_SCRCPY" "${args[@]}" >"$log" 2>&1 </dev/null
  if [[ -z $intent ]]; then
    # give scrcpy a moment, and report a startup failure instead of claiming success
    for i in {1..16}; do
      sleep 0.25
      grep -q 'New display:' "$log" && break
      if grep -q '^ERROR:' "$log"; then
        echo "scrcpy could not start: $(grep -m2 '^ERROR:' "$log" | tr '\n' ' ')  (log: logs/${log##*/})"
        return 1
      fi
    done
    echo "Opened $title. If it stays black, unlock the phone."
    return 0
  fi
  # Find the new virtual display's number in scrcpy's log, then open the screen on it.
  for i in {1..60}; do
    sleep 0.25
    id=$(grep -oP 'New display:.*\(id=\K[0-9]+' "$log" | head -n1)
    [[ -n $id ]] && break
    grep -q '^ERROR:' "$log" && break
  done
  if [[ -z $id ]]; then
    echo "Could not find the new window's display number. scrcpy said: $(grep -v '^\s*$' "$log" | tail -n1)  (log: logs/${log##*/})"
    return 1
  fi
  sleep 0.7
  out=$(hashi_adb shell "am start --display $id $intent" 2>&1)
  if grep -qE 'Error|Exception|Permission Denial|unable to resolve' <<<"$out"; then
    if [[ -n $fallback ]]; then
      hashi_adb shell "am start --display $id -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -p $fallback" >/dev/null 2>&1
      echo "Android would not open that exact screen (the app keeps it private). Opened the app instead."
      return 0
    fi
    echo "Android would not open that page: $(grep -m1 -E 'Error|Exception|Denial|unable' <<<"$out")"
    return 1
  fi
  echo "Opened $title. If it stays black, unlock the phone."
}

hashi_copy() {
  if command -v wl-copy >/dev/null 2>&1 && [[ -n ${WAYLAND_DISPLAY:-} ]]; then printf '%s' "$1" | wl-copy
  elif command -v xclip >/dev/null 2>&1; then printf '%s' "$1" | xclip -selection clipboard
  else return 1; fi
}
