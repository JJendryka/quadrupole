# Quadrupole

Measurement automation software for miniature quadrupole mass spectrometers
(Program do stanowiska pomiarowego miniaturowych kwadrupolowych spektrometrów mas).

## Requirements

- [uv](https://docs.astral.sh/uv/) (manages Python and the virtual environment)
- Python 3.14 (pinned in [`.python-version`](.python-version); `>=3.12` supported)
- Qt6 system libraries on Linux (see [`.devcontainer/Dockerfile`](.devcontainer/Dockerfile)
  for the full list, or install your distro's `libegl1 libgl1 libxcb-*` packages)

No manual `venv`/`pip` needed — uv creates and syncs `.venv` for you.

### Devcontainer vs. host venv (isolation)

The workspace folder is bind-mounted into the devcontainer, so a plain
`.venv` inside the container would be the *same files* as the host's
`.venv`. That corrupts both sides: the container venv's `pyvenv.cfg`
points at the container-only `/opt/python/...` and its wheels are built
for the container's glibc, while a host `uv sync` would overwrite it
with the host Python.

To prevent this, [`.devcontainer/devcontainer.json`](.devcontainer/devcontainer.json)
mounts a named Docker volume over `.venv` and pins
`UV_PROJECT_ENVIRONMENT` to it:

| | Outside devcontainer (host) | Inside devcontainer |
|---|---|---|
| Interpreter | `${workspaceFolder}/.venv/bin/python` | `${workspaceFolder}/.venv/bin/python` (same string) |
| Storage | `.venv/` directory on the host disk | Named volume `quadrupole-venv` (shadows the host dir) |
| Created by | `uv sync` on the host | `postCreateCommand: uv sync --group dev` in the container |

The same interpreter path therefore resolves to two completely separate
venvs. Running `uv sync` on one side never touches the other side's venv.

Resetting a venv:

```sh
# Host venv (run outside the devcontainer):
rm -rf .venv && uv sync

# Devcontainer venv (run inside the devcontainer, or from the host):
docker volume rm quadrupole-venv   # then rebuild the devcontainer
# or simply, inside the container:
uv sync --group dev                # recreates the volume venv if needed
```

> If you created a `.venv` before this isolation was added, it is
> polluted with container paths (`/opt/python/...`) and will not work
> on the host. Delete it on the host and re-run `uv sync` there.

## Quick start

```sh
# Clone, then from the repo root:
uv sync            # creates .venv and installs all dependencies from uv.lock
uv run quadrupole  # launch the app (uses configs/examples/default.json)
```

Other ways to run:

```sh
uv run python -m quadrupole -c configs/examples/default.json --log DEBUG
cp configs/examples/default.json configs/my_config.json
uv run quadrupole -c configs/my_config.json
```

## Development

```sh
uv sync --group dev   # also install dev tools (ruff, ty)
uv run ruff check src/
uv run ruff format --check src/   # or: uv run ruff format src/
uv run ty check src/
```

- Code lives in [`src/quadrupole/`](src/quadrupole/) (src layout).
  Entry point: [`src/quadrupole/main.py`](src/quadrupole/main.py) → `quadrupole` script.
- Instrument drivers: [`src/quadrupole/controllers/`](src/quadrupole/controllers/)
- Qt UI: `.ui` files in [`src/quadrupole/ui/`](src/quadrupole/ui/) are compiled to
  `*_*.py` with `pyside6-uic`. After editing a `.ui` file, regenerate, e.g.:

  ```sh
  uv run pyside6-uic src/quadrupole/ui/main_window.ui -o src/quadrupole/ui/main_window.py
  ```

  Then fix the generated `from quadrupole.* import ...` lines if needed
  (the generator emits flat imports).
- Configs: [`configs/`](configs/) — local, git-ignored. Only
  [`configs/examples/`](configs/examples/) is committed; copy an example to
  `configs/<name>.json` and pick it with `-c/--config`.
- Profiles (sweep files): [`profiles/`](profiles/) — local, git-ignored.
  Only [`profiles/examples/`](profiles/examples/) is committed; copy an
  example to `profiles/<name>.csv` to use it.

## Project layout

```
.
├── pyproject.toml          # project metadata + dependencies (uv)
├── uv.lock                 # pinned dependency resolution (commit this)
├── .python-version         # Python version for uv
├── configs/                # instrument configs (JSON, git-ignored)
│   └── examples/           # committed example config(s)
├── profiles/               # sweep profile CSVs (git-ignored)
│   └── examples/           # committed example profile(s)
└── src/quadrupole/         # application package
    ├── main.py             # entry point (quadrupole / python -m quadrupole)
    ├── gui.py, executor.py, config.py, ...
    ├── controllers/        # instrument drivers
    └── ui/                 # generated Qt UI modules + .ui sources
```

## Installing as a package

```sh
uv pip install .            # into the active venv
# or
uv tool install .           # isolated tool install
uv build                    # build wheel/sdist into dist/
```
