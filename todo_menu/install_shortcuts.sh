#!/usr/bin/env bash
# Register MATE global hotkeys:
#   ./install_shortcuts.sh [BOARD_KEY] [ADD_KEY]
# Defaults: Super+Shift+D opens the full-screen board (../todo_web), Super+D the quick capture popup.
# Re-running updates the entries; the old "Todo menu (browse)" entry is removed.
set -euo pipefail

BOARD_KEY="${1:-<Mod4><Shift>d}"
ADD_KEY="${2:-<Mod4>d}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE=/org/mate/desktop/keybindings

find_slot() {  # the customN slot with this name, if any
  local name="$1"
  for dir in $(dconf list "$BASE/" 2>/dev/null); do
    if [[ "$(dconf read "$BASE/${dir}name")" == "'$name'" ]]; then
      echo "${dir%/}"; return
    fi
  done
}

slot_for() {  # reuse our slot if it exists, otherwise take the first free customN
  local slot n=0
  slot="$(find_slot "$1")"
  if [[ -n "$slot" ]]; then echo "$slot"; return; fi
  while dconf list "$BASE/" 2>/dev/null | grep -qx "custom$n/"; do n=$((n + 1)); done
  echo "custom$n"
}

register() {
  local name="$1" action="$2" key="$3" slot
  slot="$(slot_for "$name")"
  dconf write "$BASE/$slot/name" "'$name'"
  dconf write "$BASE/$slot/action" "'$action'"
  dconf write "$BASE/$slot/binding" "'$key'"
  echo "$name -> $key ($BASE/$slot)"
}

old="$(find_slot "Todo menu (browse)")"
if [[ -n "$old" ]]; then
  dconf reset -f "$BASE/$old/"
  echo "removed old entry 'Todo menu (browse)' ($BASE/$old)"
fi

register "Todo board" "$DIR/../todo_web/open.sh" "$BOARD_KEY"
register "Todo menu (add)" "python3 \"$DIR/todo_menu.py\" add" "$ADD_KEY"

# MATE's keybindings plugin can lose track of changed / removed custom shortcuts until it is reloaded
PLUGIN=/org/mate/settings-daemon/plugins/keybindings/active
dconf write "$PLUGIN" false
sleep 1
dconf write "$PLUGIN" true
echo "reloaded MATE keybindings"
