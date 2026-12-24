# todo_mobile

iPhone version of the vimwiki todos and wiki pages. So far this is only a clickable design with made-up data;
it does not read or write your wiki yet.

- `design/build.py` + `design/logic.html`: source of the screens. `python3 design/build.py` writes `design/project/`.
- `INTEGRATION.md`: what is needed to connect it to the real wiki.
- `design/project/`: the screens for the Design canvas. They need the canvas to run and don't open on their own.

Everything for the phone lives in this folder, so the branch `iphone-app` merges without touching the other tools.
