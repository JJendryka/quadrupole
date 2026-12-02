# Quadrupole

Measurement automation software for miniature quadrupole mass spectrometers
(Program do stanowiska pomiarowego miniaturowych kwadrupolowych spektrometrów mas).

## Requirements

- [uv](https://docs.astral.sh/uv/) (manages Python and the virtual environment)
- Python 3.14 (pinned in [`.python-version`](.python-version); `>=3.12` supported)
- Qt6 system libraries on Linux (see [`.devcontainer/Dockerfile`](.devcontainer/Dockerfile)
  for the full list, or install your distro's `libegl1 libgl1 libxcb-*` packages)

No manual `venv`/`pip` needed — uv creates and syncs `.venv` for you.

## Quick start

```sh
# Clone, then from the repo root:
uv sync            # creates .venv and installs all dependencies from uv.lock
uv run quadrupole  # launch the app (uses configs/default.json)
```

Other ways to run:

```sh
uv run python -m quadrupole -c configs/default.json --log DEBUG
uv run quadrupole -c configs/quadrupole.json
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
- Configs: [`configs/`](configs/) — pick one with `-c/--config`.
- Profiles (sweep files): [`profiles/`](profiles/)

## Project layout

```
.
├── pyproject.toml          # project metadata + dependencies (uv)
├── uv.lock                 # pinned dependency resolution (commit this)
├── .python-version         # Python version for uv
├── configs/                # instrument configs (JSON)
├── profiles/               # sweep profile CSVs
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
