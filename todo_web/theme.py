"""One colour theme for the whole todo set-up: TUI, web board, popup (todo_menu), tmux, vim/nvim and WezTerm.

The themes are Sanzo Wada's colour combinations with 3–4 colours (wada_colors.json). Each one is turned into a
readable dark palette (make_palette). The choice is made in the TUI (f) or the board (Farben) and stored in
~/.config/todo_web/theme.json; choose() also writes the generated files the other programs load:

    ~/.config/todo_web/theme.tmux          ~/.tmux.conf:   source-file -q ~/.config/todo_web/theme.tmux
    ~/.vim/colors/wada.vim                 ~/.vimrc:       colorscheme wada   (nvim reads ~/.vimrc and ~/.vim)
    ~/.config/todo_web/theme_wezterm.lua   wezterm.lua:    config.colors = dofile(…)   (reloads by itself)

No third-party imports: the popup and the web server use it too.
"""
import colorsys
import json
import os
import shutil
import subprocess
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("TODO_THEME_DIR", str(Path.home() / ".config" / "todo_web")))
THEME_FILE = CONFIG_DIR / "theme.json"
OLD_TUI_FILE = CONFIG_DIR / "tui.json"  # where the TUI kept its choice before
TMUX_FILE = CONFIG_DIR / "theme.tmux"
WEZTERM_FILE = CONFIG_DIR / "theme_wezterm.lua"
VIM_FILE = Path(os.environ.get("TODO_THEME_VIM", str(Path.home() / ".vim" / "colors" / "wada.vim")))
DATA_FILE = Path(__file__).resolve().parent / "wada_colors.json"
DEFAULT = "wada-262"  # Eugenia Red, Ivory Buff, Citrine, Cossack Green


# ── colour helpers ───────────────────────────────────────────────────────────────

def _rgb(hex_):
    hex_ = hex_.lstrip("#")
    return tuple(int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _hex(rgb):
    return "#" + "".join(f"{max(0, min(255, round(c * 255))):02x}" for c in rgb)


def luminance(hex_):
    def lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c) for c in _rgb(hex_))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def mix(a, b, t):
    """a → b by t (0 … 1)."""
    return _hex(tuple(x + (y - x) * t for x, y in zip(_rgb(a), _rgb(b))))


def readable(color, background, minimum=4.5):
    """Lighten a colour until it reads on the (dark) background."""
    for step in range(11):
        candidate = mix(color, "#ffffff", step / 10)
        if contrast(candidate, background) >= minimum:
            return candidate
    return "#ffffff"


def _saturation(hex_):
    return colorsys.rgb_to_hls(*_rgb(hex_))[2]


def _hue_pick(colors, hue, width, fallback):
    """The most saturated colour within ±width degrees of hue (not too light or dark), else the fallback."""
    best, score = None, 0
    for c in colors:
        h, l, s = colorsys.rgb_to_hls(*_rgb(c))
        distance = min(abs(h * 360 - hue), 360 - abs(h * 360 - hue))
        if distance <= width and s > 0.3 and 0.2 < l < 0.7 and s * (1 - distance / (width * 2)) > score:
            best, score = c, s * (1 - distance / (width * 2))
    return best or fallback


# ── the themes ───────────────────────────────────────────────────────────────────

def combinations():
    """Wada's combinations with at least 3 colours: [{id, colors: [{name, hex}]}]."""
    try:
        with open(DATA_FILE) as handle:
            return [c for c in json.load(handle)["combinations"] if len(c["colors"]) >= 3]
    except (OSError, ValueError, KeyError):
        return []


def combination(name):
    return next((c for c in combinations() if f"wada-{c['id']}" == name), None)


def _phosphor(name, label, glow, bg):
    """A monochrome screen: everything is one phosphor colour in different brightness."""
    return {
        "name": name, "id": label, "colors": [bg, mix(glow, bg, 0.55), glow, mix(glow, "#ffffff", 0.55)],
        "names": [label], "mono": True,
        "bg": bg, "surface": mix(bg, glow, 0.07), "panel": mix(bg, glow, 0.16),
        "text": glow, "dim": mix(glow, bg, 0.4), "accent": mix(glow, "#ffffff", 0.45),
        "primary": mix(glow, bg, 0.45), "error": mix(glow, "#ffffff", 0.75),
        "success": mix(glow, bg, 0.3), "info": mix(glow, "#ffffff", 0.25), "extra": mix(glow, bg, 0.15),
    }


SPECIAL = {  # not from Wada: monochrome terminals
    "phosphor-green": _phosphor("phosphor-green", "Phosphor grün", "#33ff66", "#030a04"),
    "phosphor-amber": _phosphor("phosphor-amber", "Phosphor bernstein", "#ffb000", "#0a0600"),
}


def known(name):
    return name in SPECIAL or combination(name) is not None


def choices():
    """Every theme for the pickers: [{name, label, colors: [hex], names: [str]}], the monochrome ones first."""
    out = [{"name": p["name"], "label": p["id"], "colors": p["colors"], "names": p["names"]} for p in SPECIAL.values()]
    out += [{"name": f"wada-{c['id']}", "label": str(c["id"]), "colors": [x["hex"] for x in c["colors"]],
             "names": [x["name"] for x in c["colors"]]} for c in combinations()]
    return out


def make_palette(combo):
    """Roles for a dark theme from a combination:
    bg / surface / panel (darkest colour, darkened), text (lightest), accent (the boldest of the rest),
    primary (button colour, never red), error (reddest), success (greenest), info / extra (the others, readable),
    dim (muted text). Every colour used for text reads on bg (contrast ≥ 4.5)."""
    colors = [c["hex"] for c in combo["colors"]]
    by_light = sorted(colors, key=luminance)
    bg = mix(by_light[0], "#000000", 0.82)
    surface, panel = mix(bg, by_light[0], 0.25), mix(bg, by_light[0], 0.45)
    text = readable(by_light[-1], bg, 7)
    red, green = _hue_pick(colors, 355, 30, "#c8504f"), _hue_pick(colors, 120, 45, "#5f8f5a")
    rest = [c for c in colors if c != by_light[-1]] or colors
    free = [c for c in rest if c not in (red, green)] or rest  # the accent should not look like "overdue" / "done"
    accent = max(free, key=lambda c: _saturation(c) * (0.5 + luminance(c)))
    others = [c for c in rest if c not in (accent, red)] or [c for c in rest if c != accent] or rest
    primary = max(others, key=_saturation)
    if contrast(primary, "#ffffff") < 3 and contrast(primary, "#000000") < 3:
        primary = accent
    spare = [c for c in colors if c not in (by_light[-1], accent)] or colors
    return {
        "name": f"wada-{combo['id']}", "id": combo["id"], "colors": colors,
        "names": [c["name"] for c in combo["colors"]],
        "bg": bg, "surface": surface, "panel": panel, "text": text, "dim": mix(text, bg, 0.45),
        "accent": readable(accent, bg), "primary": primary, "error": readable(red, bg),
        "success": readable(green, bg), "info": readable(primary, bg),
        "extra": readable(spare[-1], bg),
    }


def current():
    """The chosen theme's name: the newer of theme.json and the old TUI's tui.json (an old TUI still running
    writes only that one); else the default."""
    def mtime(path):
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return 0
    for path in sorted((THEME_FILE, OLD_TUI_FILE), key=mtime, reverse=True):
        try:
            name = json.loads(path.read_text()).get("theme")
        except (OSError, ValueError, AttributeError):
            continue
        if name and known(name):
            return name
    return DEFAULT


def stamp():
    """Changes when another program chose a theme (for polling)."""
    try:
        return THEME_FILE.stat().st_mtime_ns
    except OSError:
        return 0


def palette(name=None):
    name = name or current()
    if name in SPECIAL:
        return dict(SPECIAL[name])
    combo = combination(name) or combination(DEFAULT)
    return make_palette(combo)


def choose(name):
    """Make name the theme everywhere: theme.json, the files for tmux / vim / WezTerm, reload tmux. → palette"""
    if not known(name):
        raise ValueError(f"unbekanntes Theme: {name}")
    p = palette(name)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    THEME_FILE.write_text(json.dumps({"theme": name}, indent=1))
    write_files(p)
    return p


def write_files(p=None):
    """(Re)write the generated files for tmux, vim and WezTerm; reload tmux if it runs."""
    p = p or palette()
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    TMUX_FILE.write_text(tmux_conf(p))
    WEZTERM_FILE.write_text(wezterm_lua(p))
    VIM_FILE.parent.mkdir(parents=True, exist_ok=True)
    VIM_FILE.write_text(vim_colors(p))
    if shutil.which("tmux") and os.environ.get("TODO_THEME_NO_TMUX") != "1":
        try:  # only if a tmux server runs; quiet otherwise
            subprocess.run(["tmux", "source-file", str(TMUX_FILE)], capture_output=True, timeout=3, check=False)
        except (OSError, subprocess.SubprocessError):
            pass


# ── generated files ──────────────────────────────────────────────────────────────

def css_vars(p=None):
    """The web board's colour variables (static/style.css uses these names)."""
    p = p or palette()
    variables = {
        "--bg": p["bg"], "--bg1": p["surface"], "--bg2": p["panel"],
        "--bg3": mix(p["panel"], p["text"], 0.12), "--bg4": mix(p["panel"], p["text"], 0.25),
        "--fg": p["text"], "--fg2": mix(p["text"], p["bg"], 0.2), "--dim": p["dim"],
        "--red": p["error"], "--green": p["success"], "--yellow": p["accent"],
        "--yellow2": mix(p["accent"], p["bg"], 0.2), "--blue": p["info"], "--purple": p["extra"],
        "--aqua": mix(p["success"], p["info"], 0.5), "--orange": mix(p["error"], p["accent"], 0.5),
    }
    return ":root {\n" + "".join(f"  {k}: {v};\n" for k, v in variables.items()) + "}\n"


TMUX_SCRIPTS = str(Path.home()) + "/.tmux/plugins/tmux/scripts"


def tmux_conf(p):
    bg, text = p["bg"], p["text"]
    return f"""# generated by todo_web/theme.py: theme {p['name']} ({', '.join(p['names'])})
# chosen in the todo TUI (f) or the board (Farben); do not edit, it is rewritten on every choice
set -g status-style "bg={p['panel']},fg={text}"
set -g message-style "bg={p['panel']},fg={text}"
set -g status-left "#[bg={p['success']},fg={bg}]#{{?client_prefix,#[bg={p['accent']}],}} ☺ "
set -g status-right "#[fg={bg},bg={p['error']}] #({TMUX_SCRIPTS}/battery.sh) #[fg={bg},bg={p['info']}] #({TMUX_SCRIPTS}/network.sh) #[fg={bg},bg={p['accent']}] #({TMUX_SCRIPTS}/weather_wrapper.sh true true '') "
setw -g window-status-current-style "fg={p['accent']},bold"
set -g pane-border-style "fg={p['panel']}"
set -g pane-active-border-style "fg={p['accent']}"
set -g mode-style "bg={p['accent']},fg={bg}"
set -gq popup-border-style "fg={p['accent']}"
set -gq popup-style "bg={bg},fg={text}"
"""


def wezterm_lua(p):
    bg, text = p["bg"], p["text"]
    ansi = [p["surface"], p["error"], p["success"], p["accent"], p["info"], p["extra"],
            mix(p["success"], p["info"], 0.5), mix(text, bg, 0.15)]
    brights = [p["dim"]] + [mix(c, "#ffffff", 0.25) for c in ansi[1:7]] + [text]
    lua_list = lambda items: "{ " + ", ".join(f"'{c}'" for c in items) + " }"  # noqa: E731
    return f"""-- generated by todo_web/theme.py: theme {p['name']} ({', '.join(p['names'])})
-- wezterm.lua loads it (config.colors) and reloads by itself when it changes; do not edit
return {{
  foreground = '{text}', background = '{bg}',
  cursor_bg = '{p['accent']}', cursor_fg = '{bg}', cursor_border = '{p['accent']}',
  selection_bg = '{p['panel']}', selection_fg = '{text}',
  split = '{p['panel']}', scrollbar_thumb = '{p['panel']}',
  ansi = {lua_list(ansi)},
  brights = {lua_list(brights)},
}}
"""


def vim_colors(p):
    """A small vim/nvim colour scheme in the theme's colours (Normal keeps the terminal background)."""
    bg, text, dim = p["bg"], p["text"], p["dim"]
    groups = [
        ("Normal", text, "NONE", ""), ("NormalFloat", text, p["surface"], ""), ("FloatBorder", p["accent"], p["surface"], ""),
        ("Comment", dim, "", "italic"), ("Constant", p["extra"], "", ""), ("String", p["success"], "", ""),
        ("Character", p["success"], "", ""), ("Number", p["extra"], "", ""), ("Boolean", p["extra"], "", ""),
        ("Identifier", text, "", ""), ("Function", p["info"], "", ""), ("Statement", p["accent"], "", "bold"),
        ("Keyword", p["accent"], "", "bold"), ("PreProc", p["error"], "", ""), ("Type", p["info"], "", ""),
        ("Special", p["accent"], "", ""), ("Delimiter", dim, "", ""), ("Underlined", p["info"], "", "underline"),
        ("Error", p["error"], "", "bold"), ("Todo", bg, p["accent"], "bold"),
        ("LineNr", dim, "", ""), ("CursorLineNr", p["accent"], "", "bold"), ("CursorLine", "", p["surface"], ""),
        ("ColorColumn", "", p["surface"], ""), ("SignColumn", dim, "NONE", ""), ("Visual", "", p["panel"], ""),
        ("Search", bg, p["accent"], ""), ("IncSearch", bg, p["error"], ""), ("CurSearch", bg, p["error"], ""),
        ("MatchParen", p["accent"], p["panel"], "bold"), ("Pmenu", text, p["surface"], ""),
        ("PmenuSel", bg, p["accent"], "bold"), ("PmenuSbar", "", p["panel"], ""), ("PmenuThumb", "", dim, ""),
        ("StatusLine", text, p["panel"], ""), ("StatusLineNC", dim, p["surface"], ""), ("VertSplit", p["panel"], "NONE", ""),
        ("WinSeparator", p["panel"], "NONE", ""), ("TabLine", dim, p["surface"], ""), ("TabLineSel", bg, p["accent"], "bold"),
        ("TabLineFill", "", p["surface"], ""), ("Title", p["accent"], "", "bold"), ("Directory", p["info"], "", ""),
        ("NonText", p["panel"], "", ""), ("SpecialKey", p["panel"], "", ""), ("Folded", dim, p["surface"], ""),
        ("FoldColumn", dim, "NONE", ""), ("ErrorMsg", p["error"], "", "bold"), ("WarningMsg", p["accent"], "", ""),
        ("MoreMsg", p["success"], "", ""), ("Question", p["success"], "", ""), ("ModeMsg", text, "", "bold"),
        ("WildMenu", bg, p["accent"], ""), ("DiffAdd", "", mix(bg, p["success"], 0.25), ""),
        ("DiffChange", "", mix(bg, p["info"], 0.2), ""), ("DiffDelete", p["error"], mix(bg, p["error"], 0.15), ""),
        ("DiffText", "", mix(bg, p["accent"], 0.35), ""),
        ("VimwikiHeader1", p["accent"], "", "bold"), ("VimwikiHeader2", p["success"], "", "bold"),
        ("VimwikiHeader3", p["info"], "", "bold"), ("VimwikiHeader4", p["extra"], "", "bold"),
        ("VimwikiHeader5", p["error"], "", "bold"), ("VimwikiHeader6", text, "", "bold"),
        ("VimwikiLink", p["info"], "", "underline"), ("VimwikiCheckBoxDone", dim, "", "strikethrough"),
        ("VimwikiListTodo", p["accent"], "", "bold"), ("VimwikiCode", p["extra"], "", ""),
    ]
    lines = [f'" generated by todo_web/theme.py: theme {p["name"]} ({", ".join(p["names"])})',
             '" chosen in the todo TUI (f) or the board (Farben); do not edit, it is rewritten on every choice',
             "set background=dark", "hi clear", 'if exists("syntax_on") | syntax reset | endif',
             'let g:colors_name = "wada"']
    for group, fg, bgc, attr in groups:
        parts = [f"hi {group}"]
        if fg:
            parts.append(f"guifg={fg}")
        if bgc:
            parts.append(f"guibg={bgc}")
        parts.append(f"gui={attr or 'NONE'} cterm={attr or 'NONE'}")
        lines.append(" ".join(parts))
    lines.append("hi! link EndOfBuffer NonText")
    return "\n".join(lines) + "\n"
