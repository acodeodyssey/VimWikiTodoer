import re
import os
import subprocess
import tempfile
import argparse
from colorama import init, Fore, Back, Style

# Initialize colorama
init(autoreset=True)

# Define Gruvbox colors in RGB
GRUVBOX_COLORS = {
    'bg': (60, 56, 54),
    'fg': (235, 219, 178),
    'yellow': (215, 153, 33),
    'green': (184, 187, 38),
    'red': (251, 73, 52),
    'blue': (131, 165, 152),
    'purple': (211, 134, 155),
    'aqua': (142, 192, 124),
}


def load_env_file():
    """TODO_* settings from ~/.config/todo_web/env (written by install.sh), so that hotkeys and other
    starts without a shell profile get them too. Variables that are already set win."""
    path = os.environ.get("TODO_ENV_FILE") or os.path.expanduser("~/.config/todo_web/env")
    try:
        with open(path, encoding="utf-8") as file:
            lines = file.read().splitlines()
    except OSError:
        return
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and key.strip().startswith("TODO_"):
            os.environ.setdefault(key.strip(), value.strip())


load_env_file()
VIMWIKI_DIR = os.path.expanduser(os.environ.get("TODO_VIMWIKI_DIR", "~/vimwiki"))
INDEX_FILE = os.path.join(VIMWIKI_DIR, "index.wiki")


def rgb_to_ansi(color):
    return f'\033[38;2;{color[0]};{color[1]};{color[2]}m'


# ── Existing helpers ───────────────────────────────────────────────────────────

def find_linked_files():
    linked_files = []
    link_pattern = r"\[\[([^\]]+)\]\]"
    with open(INDEX_FILE, "r") as file:
        for line in file:
            match = re.findall(link_pattern, line)
            if match:
                for link in match:
                    link = link.split("|")[0].strip()  # [[target|description]]
                    if not link or link.startswith(("file:", "http:", "https:", "local:")):
                        continue
                    if not link.endswith(".wiki"):
                        link += ".wiki"
                    linked_files.append(os.path.join(VIMWIKI_DIR, link))
    return linked_files


def load_todos_from_file(file_path):
    todos = []
    with open(file_path, "r") as file:
        lines = file.readlines()
        for idx, line in enumerate(lines):
            match = re.match(r"^\s*-\s\[([ .oOxX])\]\s(.+)", line)
            if match:
                todos.append((file_path, idx, match.group(1), match.group(2)))
    return todos, lines


def load_all_todos():
    todos = []
    all_lines = {}
    files_to_check = [INDEX_FILE] + find_linked_files()
    for file_path in files_to_check:
        if not os.path.isfile(file_path):  # linked, but the page was never created
            continue
        file_todos, lines = load_todos_from_file(file_path)
        todos.extend(file_todos)
        all_lines[file_path] = lines
    return todos, all_lines


def toggle_todo_in_file(file_path, line_idx, lines):
    line = lines[line_idx]
    match = re.match(r"^(\s*-\s\[)([ .oOxX])(\])", line)
    if match:
        new_status = " " if match.group(2) in "xX" else "x"
        lines[line_idx] = match.group(1) + new_status + line[match.end(2):]
    with open(file_path, "w") as file:
        file.writelines(lines)


def delete_todo_in_file(file_path, line_idx, lines):
    del lines[line_idx]
    with open(file_path, "w") as file:
        file.writelines(lines)


def display_todos(todos):
    from collections import defaultdict
    grouped = defaultdict(list)
    for i, (file, line_idx, status, text) in enumerate(todos, start=1):
        grouped[file].append((i, line_idx, status, text))

    print(f"{rgb_to_ansi(GRUVBOX_COLORS['yellow'])}{Style.BRIGHT}Your TODOs:{Style.RESET_ALL}")
    for file, items in grouped.items():
        relative_file = os.path.relpath(file, VIMWIKI_DIR)
        heading = relative_file[:-5] if relative_file.endswith('.wiki') else relative_file
        print(f"\n{rgb_to_ansi(GRUVBOX_COLORS['purple'])}{Style.BRIGHT}== {heading} =={Style.RESET_ALL}")
        for i, line_idx, status, text in items:
            checkbox = f"[{status}]"
            color = 'green' if status in "xX" else ('red' if status == " " else 'yellow')
            checkbox_colored = rgb_to_ansi(GRUVBOX_COLORS[color]) + checkbox
            print(f"{rgb_to_ansi(GRUVBOX_COLORS['blue'])}{i}. {checkbox_colored} {text} ({rgb_to_ansi(GRUVBOX_COLORS['aqua'])}{heading}:{line_idx + 1})")


def toggle_multiple_todos(todo_numbers, todos, all_lines):
    for num in todo_numbers:
        if 1 <= num <= len(todos):
            file_path, line_idx, _, _ = todos[num - 1]
            toggle_todo_in_file(file_path, line_idx, all_lines[file_path])
            print(f"{rgb_to_ansi(GRUVBOX_COLORS['green'])}TODO #{num} updated!{Style.RESET_ALL}")
        else:
            print(f"{rgb_to_ansi(GRUVBOX_COLORS['red'])}Invalid TODO number: {num}{Style.RESET_ALL}")


def delete_todo_by_number(todo_number, todos, all_lines):
    if 1 <= todo_number <= len(todos):
        file_path, line_idx, _, _ = todos[todo_number - 1]
        delete_todo_in_file(file_path, line_idx, all_lines[file_path])
        print(f"{rgb_to_ansi(GRUVBOX_COLORS['red'])}TODO #{todo_number} deleted!{Style.RESET_ALL}")
    else:
        print(f"{rgb_to_ansi(GRUVBOX_COLORS['red'])}Invalid TODO number: {todo_number}{Style.RESET_ALL}")


def delete_all_completed_todos(todos, all_lines):
    """Move all completed todos to history.wiki (same archive as the popup and the board),
    instead of deleting them for good."""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "todo_menu"))
    import todo_menu as tm  # imported here: todo_menu itself imports this module
    count = tm.archive_done(todos)
    print(f"{rgb_to_ansi(GRUVBOX_COLORS['green'])}{count} completed TODO(s) moved to history.wiki!{Style.RESET_ALL}")
    return count


def find_file_by_substring(substring):
    matching_files = []
    for root, dirs, files in os.walk(VIMWIKI_DIR):
        for file in files:
            if file.endswith(".wiki") and substring in file:
                matching_files.append(os.path.join(root, file))
    return matching_files


def add_todo_to_file(substring, todo_text):
    """Find a file by substring and append a new TODO. Returns chosen path or None."""
    matching_files = find_file_by_substring(substring)

    if not matching_files:
        print(f"{rgb_to_ansi(GRUVBOX_COLORS['red'])}No files found matching substring: {substring}{Style.RESET_ALL}")
        return None

    if len(matching_files) > 1:
        print(f"{rgb_to_ansi(GRUVBOX_COLORS['yellow'])}Multiple files found:{Style.RESET_ALL}")
        for idx, file in enumerate(matching_files, start=1):
            print(f"{rgb_to_ansi(GRUVBOX_COLORS['blue'])}{idx}. {file}")
        choice = input("Enter the number of the file you want to add the TODO to: ")
        try:
            chosen_file = matching_files[int(choice) - 1]
        except (ValueError, IndexError):
            print(f"{rgb_to_ansi(GRUVBOX_COLORS['red'])}Invalid choice.{Style.RESET_ALL}")
            return None
    else:
        chosen_file = matching_files[0]

    with open(chosen_file, "a") as file:
        file.write(f"\n- [ ] {todo_text}\n")
    print(f"{rgb_to_ansi(GRUVBOX_COLORS['green'])}New TODO added to {chosen_file}: {todo_text}{Style.RESET_ALL}")
    return chosen_file


def pick_file_fzf():
    """Use fzf to interactively pick a .wiki file from VIMWIKI_DIR."""
    files = []
    for root, dirs, fs in os.walk(VIMWIKI_DIR):
        for f in sorted(fs):
            if f.endswith(".wiki"):
                files.append(os.path.join(root, f))

    if not files:
        print(f"{rgb_to_ansi(GRUVBOX_COLORS['red'])}No .wiki files found in {VIMWIKI_DIR}{Style.RESET_ALL}")
        return None

    display_names = [os.path.relpath(f, VIMWIKI_DIR) for f in files]
    lines = "\n".join(display_names)

    try:
        # Write choices to a temp file and pipe via /dev/stdin so fzf can
        # attach to the real tty — required inside tmux/guake.
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as tmp:
            tmp.write(lines)
            tmp_path = tmp.name

        with open(tmp_path) as inp, open("/dev/tty") as tty, \
             tempfile.NamedTemporaryFile(mode="r", suffix=".txt", delete=False) as out:
            out_path = out.name

        ret = subprocess.call(
            ["fzf", "--prompt", "Add voice TODO to > ", "--height", "40%", "--reverse"],
            stdin=open(tmp_path),
            stdout=open(out_path, "w"),
        )
        os.unlink(tmp_path)

        if ret != 0:
            print(f"{rgb_to_ansi(GRUVBOX_COLORS['red'])}No file selected.{Style.RESET_ALL}")
            os.unlink(out_path)
            return None

        chosen_rel = open(out_path).read().strip()
        os.unlink(out_path)
        return os.path.join(VIMWIKI_DIR, chosen_rel)

    except FileNotFoundError:
        return pick_file_terminal(files)


def pick_file_terminal(files):
    """Numbered list fallback when fzf is unavailable."""
    print(f"{rgb_to_ansi(GRUVBOX_COLORS['yellow'])}Available wiki files:{Style.RESET_ALL}")
    for i, f in enumerate(files, 1):
        rel = os.path.relpath(f, VIMWIKI_DIR)
        print(f"  {rgb_to_ansi(GRUVBOX_COLORS['blue'])}{i:>2}. {rel}{Style.RESET_ALL}")
    while True:
        try:
            choice = input(f"Pick [1-{len(files)}]: ").strip()
            idx = int(choice) - 1
            if 0 <= idx < len(files):
                return files[idx]
        except (ValueError, KeyboardInterrupt):
            print(f"{rgb_to_ansi(GRUVBOX_COLORS['red'])}Cancelled.{Style.RESET_ALL}")
            return None
        print("Invalid choice, try again.")


def record_until_enter(sample_rate=16000):
    """Record audio until Enter is pressed. Returns path to temp .wav file."""
    try:
        import sounddevice as sd
        import soundfile as sf
        import numpy as np
        import threading
    except ImportError:
        raise SystemExit("Missing audio deps. Run: pip install sounddevice soundfile numpy")

    chunks = []
    stop_event = threading.Event()

    def callback(indata, frames, time, status):
        if not stop_event.is_set():
            chunks.append(indata.copy())

    print(f"{rgb_to_ansi(GRUVBOX_COLORS['aqua'])}🎙  Recording… press [Enter] to stop.{Style.RESET_ALL}")
    with sd.InputStream(samplerate=sample_rate, channels=1, dtype="float32", callback=callback):
        input()
        stop_event.set()

    print(f"{rgb_to_ansi(GRUVBOX_COLORS['green'])}✅  Recording done.{Style.RESET_ALL}")
    audio = np.concatenate(chunks, axis=0)
    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    sf.write(tmp.name, audio, sample_rate)
    return tmp.name


def record_fixed(duration, sample_rate=16000):
    """Record for a fixed number of seconds. Returns path to temp .wav file."""
    try:
        import sounddevice as sd
        import soundfile as sf
    except ImportError:
        raise SystemExit("Missing audio deps. Run: pip install sounddevice soundfile numpy")

    print(f"{rgb_to_ansi(GRUVBOX_COLORS['aqua'])}🎙  Recording for {duration}s… speak now!{Style.RESET_ALL}")
    audio = sd.rec(int(duration * sample_rate), samplerate=sample_rate, channels=1, dtype="float32")
    sd.wait()
    print(f"{rgb_to_ansi(GRUVBOX_COLORS['green'])}✅  Recording done.{Style.RESET_ALL}")
    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    sf.write(tmp.name, audio, sample_rate)
    return tmp.name


def transcribe(audio_path, model_name="base"):
    """Transcribe audio with local Whisper. Returns transcribed string."""
    try:
        import whisper
    except ImportError:
        raise SystemExit("Missing whisper. Run: pip install openai-whisper")

    print(f"{rgb_to_ansi(GRUVBOX_COLORS['yellow'])}🔍  Transcribing with Whisper ({model_name})…{Style.RESET_ALL}")
    model = whisper.load_model(model_name)
    result = model.transcribe(audio_path, fp16=False)
    return result["text"].strip()


def voice_add_todo(model_name="base", duration=0):
    """Full voice → todo flow: pick file → record → transcribe → confirm → append."""

    # 1. Pick target file via fzf
    target = pick_file_fzf()
    if not target:
        return

    print(f"{rgb_to_ansi(GRUVBOX_COLORS['purple'])}→ Will append to: {os.path.relpath(target, VIMWIKI_DIR)}{Style.RESET_ALL}\n")

    # 2. Record
    if duration > 0:
        audio_path = record_fixed(duration)
    else:
        audio_path = record_until_enter()

    try:
        # 3. Transcribe
        text = transcribe(audio_path, model_name)
        if not text:
            print(f"{rgb_to_ansi(GRUVBOX_COLORS['red'])}⚠️  Nothing transcribed. Try again.{Style.RESET_ALL}")
            return

        print(f"\n{rgb_to_ansi(GRUVBOX_COLORS['fg'])}📣  Heard: \"{text}\"{Style.RESET_ALL}")

        # 4. Pre-filled inline edit — cursor starts at end of transcribed text
        import readline
        readline.set_startup_hook(lambda: readline.insert_text(text))
        try:
            final_text = input(f"{rgb_to_ansi(GRUVBOX_COLORS['yellow'])}Edit: {Style.RESET_ALL}").strip()
        finally:
            readline.set_startup_hook(None)
        if not final_text:
            final_text = text

        # 5. Confirm
        confirm = input(f"{rgb_to_ansi(GRUVBOX_COLORS['yellow'])}Add this todo? [Y/n]: {Style.RESET_ALL}").strip().lower()
        if confirm in ("", "y", "yes"):
            with open(target, "a") as f:
                f.write(f"\n- [ ] {final_text}\n")
            rel = os.path.relpath(target, VIMWIKI_DIR)
            print(f"{rgb_to_ansi(GRUVBOX_COLORS['green'])}📝  Added to {rel}: - [ ] {final_text}{Style.RESET_ALL}")
        else:
            print(f"{rgb_to_ansi(GRUVBOX_COLORS['red'])}Discarded.{Style.RESET_ALL}")
    finally:
        os.unlink(audio_path)


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Manage Vimwiki TODOs")
    parser.add_argument("--list", action="store_true", help="Display all TODOs")
    parser.add_argument("--toggle", type=str, help="Comma-separated TODO numbers to toggle")
    parser.add_argument("--add", type=str, help="Add a new TODO (substring:todo_text)")
    parser.add_argument("--delete", type=int, help="Delete a specific TODO by number")
    parser.add_argument("--delete-completed", action="store_true", help="Move all completed TODOs to history.wiki")
    # Voice args
    parser.add_argument("--voice", action="store_true",
                        help="Record a voice memo and add it as a TODO (uses fzf to pick file)")
    parser.add_argument("--voice-model", type=str, default="base",
                        choices=["tiny", "base", "small", "medium", "large"],
                        help="Whisper model size for --voice (default: base)")
    parser.add_argument("--voice-duration", type=int, default=0,
                        help="Fixed recording duration in seconds for --voice (default: 0 = press Enter to stop)")

    args = parser.parse_args()

    # Voice mode doesn't need todos loaded first
    if args.voice:
        voice_add_todo(model_name=args.voice_model, duration=args.voice_duration)
        return

    todos, all_lines = load_all_todos()

    if not todos and not args.add:
        print("No TODOs found!")
        return

    if args.list:
        display_todos(todos)

    if args.toggle:
        try:
            todo_numbers = [int(n) for n in args.toggle.split(",")]
            toggle_multiple_todos(todo_numbers, todos, all_lines)
        except ValueError:
            print("Invalid input! Please provide TODO numbers as a comma-separated list.")

    if args.add:
        try:
            substring, todo_text = args.add.split(":", 1)
            add_todo_to_file(substring, todo_text)
        except ValueError:
            print("Invalid format for --add. Use: --add substring:todo_text")

    if args.delete is not None:
        delete_todo_by_number(args.delete, todos, all_lines)

    if args.delete_completed:
        delete_all_completed_todos(todos, all_lines)


if __name__ == "__main__":
    main()
