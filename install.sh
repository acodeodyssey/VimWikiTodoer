#!/usr/bin/env bash
# Install the todo board: tmux, zsh, Python packages, settings file and the command `tdb`.
#   ./install.sh [--wiki DIR] [--llm-url URL] [--search-url URL] [--shortcuts] [--no-deps] [--no-system]
#     --wiki DIR        folder with index.wiki (asked for if not set yet, default ~/vimwiki)
#     --llm-url URL     ollama server (optional)
#     --search-url URL  SearXNG server (optional)
#     --shortcuts       also register the MATE hotkeys (Super+D popup, Super+Shift+D board)
#     --no-deps         don't install Python packages
#     --no-system       don't install tmux and zsh (otherwise missing ones are installed, with sudo)
# Safe to run again: settings you don't pass are kept.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${TODO_ENV_FILE:-$HOME/.config/todo_web/env}"
BIN="$HOME/.local/bin"
WIKI='' LLM='' SEARCH='' SHORTCUTS='' DEPS=1 SYSTEM=1

die() { echo "error: $*" >&2; exit 1; }
usage() { sed -n '2,10s/^# \{0,1\}//p' "${BASH_SOURCE[0]}"; }

while (($#)); do
  case "$1" in
    --wiki|--llm-url|--search-url)
      [[ -n "${2:-}" ]] || die "$1 needs a value"
      case "$1" in --wiki) WIKI="$2" ;; --llm-url) LLM="$2" ;; *) SEARCH="$2" ;; esac
      shift 2 ;;
    --shortcuts) SHORTCUTS=1; shift ;;
    --no-deps) DEPS=; shift ;;
    --no-system) SYSTEM=; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "unknown option: $1" ;;
  esac
done

command -v python3 >/dev/null || die "python3 not found"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || die "Python 3.9 or newer is needed"

install_system() {  # install_system PACKAGE…: with the package manager of this system
  local sudo=()
  if command -v brew >/dev/null; then brew install "$@"; return; fi
  if ((EUID != 0)); then
    command -v sudo >/dev/null || die "sudo not found, please install yourself: $* (or use --no-system)"
    sudo=(sudo)
  fi
  if command -v apt-get >/dev/null; then
    "${sudo[@]}" apt-get update && "${sudo[@]}" apt-get install -y "$@"
  elif command -v dnf >/dev/null; then "${sudo[@]}" dnf install -y "$@"
  elif command -v pacman >/dev/null; then "${sudo[@]}" pacman -S --needed --noconfirm "$@"
  elif command -v zypper >/dev/null; then "${sudo[@]}" zypper --non-interactive install "$@"
  else die "no known package manager, please install yourself: $* (or use --no-system)"
  fi
}
if [[ -n "$SYSTEM" ]]; then
  missing=()
  for tool in tmux zsh; do command -v "$tool" >/dev/null || missing+=("$tool"); done
  if ((${#missing[@]})); then
    echo "installing: ${missing[*]}"
    install_system "${missing[@]}" || die "could not install ${missing[*]} (--no-system skips this)"
  else
    echo "tmux and zsh: already there"
  fi
fi

has_deps() {
  python3 - <<'PY' 2>/dev/null
import colorama, dateutil, flask, rich, termcolor
from importlib.metadata import version
assert tuple(map(int, version("textual").split(".")[:2])) >= (8, 2)
PY
}
if [[ -n "$DEPS" ]]; then
  if has_deps; then
    echo "Python packages: already there"
  else
    python3 -m pip install --user -r "$DIR/requirements.txt" || die "pip failed. If your system Python is \
externally managed, activate a virtual environment, run 'pip install -r requirements.txt' there and then ./install.sh --no-deps"
  fi
fi
python3 -c 'import tkinter' 2>/dev/null || echo "note: the popup (todo_menu) needs tkinter (Debian/Ubuntu: sudo apt install python3-tk)"

setting() {  # setting KEY VALUE: replace or add one line, keep the rest
  local tmp
  tmp="$(mktemp "$ENV_FILE.XXXXXX")"
  grep -v "^$1=" "$ENV_FILE" >"$tmp" || true
  printf '%s=%s\n' "$1" "$2" >>"$tmp"
  mv "$tmp" "$ENV_FILE"
}
mkdir -p "$(dirname "$ENV_FILE")" "$BIN"
[[ -e "$ENV_FILE" ]] || echo "# private settings of VimWikiTodoer (KEY=value, no quotes needed)" >"$ENV_FILE"
chmod 600 "$ENV_FILE"

if [[ -z "$WIKI" ]] && ! grep -q '^TODO_VIMWIKI_DIR=' "$ENV_FILE"; then
  [[ ! -t 0 ]] || read -r -p "Vimwiki folder (with index.wiki) [~/vimwiki]: " WIKI
  WIKI="${WIKI:-$HOME/vimwiki}"
fi
if [[ -n "$WIKI" ]]; then
  WIKI="${WIKI/#\~/$HOME}"
  [[ -f "$WIKI/index.wiki" ]] || die "no index.wiki in $WIKI (use --wiki DIR)"
  setting TODO_VIMWIKI_DIR "$(cd "$WIKI" && pwd)"
fi
[[ -z "$LLM" ]] || setting TODO_LLM_URL "$LLM"
[[ -z "$SEARCH" ]] || setting TODO_SEARCH_URL "$SEARCH"
echo "settings: $ENV_FILE"

LAUNCHER="$BIN/tdb"
if [[ -e "$LAUNCHER" ]] && ! grep -q "VimWikiTodoer launcher" "$LAUNCHER"; then
  die "$LAUNCHER exists and is not from this script, not overwriting it"
fi
printf '#!/usr/bin/env bash\n# VimWikiTodoer launcher (install.sh)\nexec %q %q "$@"\n' \
  "$(command -v python3)" "$DIR/todo_web/tui.py" >"$LAUNCHER"
chmod +x "$LAUNCHER"
echo "command:  $LAUNCHER"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "note: add $BIN to your PATH" ;; esac

if [[ -n "$SHORTCUTS" ]]; then
  command -v dconf >/dev/null || die "--shortcuts needs dconf (MATE desktop)"
  bash "$DIR/todo_menu/install_shortcuts.sh"
fi
echo "Done. Start the board with: tdb"
