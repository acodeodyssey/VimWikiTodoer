# VimWikiTodoer
Manage vimwiki todos from the terminal, a popup, the browser or a simple command line script.

| part | what it is |
|---|---|
| [`todo_web/tui.py`](todo_web/README.md) | **tdb**: full-screen todo board in the terminal (Textual): today, kanban, matrix, week, journal, projects |
| [`todo_web/server.py`](todo_web/README.md) | the same board in the browser (Flask, localhost only) |
| [`todo_menu/`](todo_menu/README.md) | quick capture popup (Tk) |
| `todo_helper.py` | the original command line script, also used by the others |

## Terminal board (tdb)

```bash
git clone https://github.com/acodeodyssey/VimWikiTodoer.git
cd VimWikiTodoer
./install.sh --wiki ~/vimwiki    # folder with your index.wiki
tdb                              # or: tdb --wiki DIR
```

`install.sh` installs tmux and zsh if they are missing (with sudo, `--no-system` skips that) and the Python packages, writes your settings to `~/.config/todo_web/env` (outside the repo)
and creates the command `~/.local/bin/tdb`. Run it again to change a setting; `./install.sh --help` lists all
options, e.g. `--shortcuts` for the MATE hotkeys.

Press `?` in the board for all keys. Todos are read from the pages linked in `index.wiki`.
Keep the folders together: the board needs `todo_menu/` and `todo_helper.py`.

Optional: GitLab and calendar (`~/.config/todo_web/config.json`, keep it private), a local LLM via ollama
(`TODO_LLM_URL`, default `http://localhost:11434`) and web search via SearXNG (`TODO_SEARCH_URL`).
Choosing a colour theme also writes theme files for tmux, vim and WezTerm, see [todo_web/README.md](todo_web/README.md).

# Command line script (`todo_helper.py`)

## Prerequisites

Before you begin, ensure you have the following:

1. **Python**: Make sure Python 3 is installed on your system. You can verify this by running:

    ```bash
    python --version
    ```

2. **Vimwiki**: Ensure that you have Vimwiki set up in your Vim configuration and your wiki directory is accessible.

3. **Required Libraries**: This program requires the `colorama` and `termcolor` libraries for colored output. You can install them using `pip`.

---

## Installation

Follow these steps to install and set up the program:

### 1. Clone the Repository (if applicable)

If this program is in a Git repository, clone it:

```bash
git clone https://github.com/acodeodyssey/VimWikiTodoer.git
cd VimWikiTodoer
```

### Install Dependencies
```bash
pip install -r requirements.txt
```

## Usage
### 1. Display all TODOs
To list all your TODOs from index.wiki and linked files:

```bash
python todo_helper.py --list
```
### 2. Toggle TODOs
To toggle (check off or uncheck) a specific TODO, use the --toggle argument with a comma-separated list of TODO numbers:
```bash
python todo_helper.py --toggle 1,3,5
```
### 3. Add a new TODO to a File
To add a new TODO to a file containing a specific substring in its name:

```bash
python todo_helper.py --add "file_substring:Your new task description"

```
For example, to add a TODO to a file with project in its name:
```bash
python todo_helper.py --add "project:Finish documentation"

```
### 4. Delete a Specific TODO
To delete a specific TODO, use the --delete argument with the TODO number:

```bash
python todo_helper.py --delete 3

```
### 5. Delete All Completed TODOs
```bash
python todo_helper.py --delete-completed
```
