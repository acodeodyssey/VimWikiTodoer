#!/usr/bin/env bash
# Start the todo web view if it isn't running and open it as a full-screen app window.
# If the board window is already open, it is only brought to the front (reloaded if the server was restarted).
#   ./open.sh                 full screen (F11 leaves it)
#   TODO_WEB_WINDOW=max ./open.sh   maximized window instead
set -euo pipefail

PORT="${TODO_WEB_PORT:-5124}"
URL="http://127.0.0.1:${PORT}/"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

PROFILE="${TODO_WEB_PROFILE:-$HOME/.cache/todo_web_browser}"
RESTARTED=

# a server still running old code (stale) is restarted
if curl -s -m 1 "${URL}api/version" | grep -q '"stale": *true'; then
  RESTARTED=1
  pkill -f "python3 $DIR/server.py" || true
  for _ in $(seq 30); do curl -s -o /dev/null -m 1 "${URL}api/version" || break; sleep 0.1; done
fi

if ! curl -s -o /dev/null -m 1 "${URL}api/version"; then
  mkdir -p "$HOME/.cache"
  nohup python3 "$DIR/server.py" >"$HOME/.cache/todo_web.log" 2>&1 &
  for _ in $(seq 60); do
    curl -s -o /dev/null -m 1 "${URL}api/version" && break
    sleep 0.1
  done
fi

# board window already open: bring it to the front instead of opening a second one
board_window() {  # a window of the browser process running with our profile
  command -v wmctrl >/dev/null || return 0
  local pids
  pids="$(pgrep -f -- "--user-data-dir=$PROFILE" | paste -sd'|')"
  [[ -n "$pids" ]] || return 0
  wmctrl -lp 2>/dev/null | awk -v re="^($pids)\$" '$3 ~ re {print $1; exit}'
}
win="$(board_window)"
if [[ -n "$win" ]]; then
  wmctrl -i -a "$win"
  if [[ -n "$RESTARTED" ]] && command -v xdotool >/dev/null; then
    sleep 0.2
    xdotool key --clearmodifiers F5 2>/dev/null || true
  fi
  exit 0
fi

WINDOW="--start-fullscreen"
[[ "${TODO_WEB_WINDOW:-}" == "max" ]] && WINDOW="--start-maximized"

for browser in google-chrome chromium chromium-browser; do
  if command -v "$browser" >/dev/null; then
    # own profile: a separate app window that doesn't mix with your normal browser session
    exec "$browser" --app="$URL" "$WINDOW" --lang=de-DE \
      --user-data-dir="$PROFILE" >/dev/null 2>&1
  fi
done
exec xdg-open "$URL"
