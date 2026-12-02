# Quadrupole

Qt6 desktop application for driving lab instruments, running parameter sweeps,
and visualising results live in 1D / 2D / 3D and time charts.

## Table of Contents

- [Overview](#overview)
- [Requirements](#requirements)
- [Quick Start](#quick-start)
- [Usage](#usage)
  - [Command-line options](#command-line-options)
  - [Configuration files](#configuration-files)
  - [Sweep profiles](#sweep-profiles)
  - [Output and logs](#output-and-logs)
- [Supported Instruments](#supported-instruments)
- [Development](#development)
  - [Project layout](#project-layout)
  - [Lint and type check](#lint-and-type-check)
  - [Qt UI files](#qt-ui-files)
  - [Devcontainer](#devcontainer)
- [Installing as a Package](#installing-as-a-package)
- [Troubleshooting](#troubleshooting)

## Overview

Quadrupole connects to a set of instruments described in a JSON config,
exposes their parameters in a dock panel, and executes measurement sweeps
in a background thread while updating charts in real time.

Main capabilities:

- **Instrument control** — pluggable drivers in
  [`src/quadrupole/controllers/`](src/quadrupole/controllers/), all connected
  through the shared VISA transport in
  [`src/quadrupole/device.py`](src/quadrupole/device.py) (`pyvisa` +
  `pyvisa-py`, `ResourceManager("@py")`) using a VISA resource `address`
  per controller (LAN/VXI-11, USB, GPIB, serial/ASRL or raw TCP socket).
- **Sweeps** — two linear sweeps (`sweepOne`, `sweepTwo`) plus a file-based
  sweep from a CSV profile, with optional logarithmic spacing.
- **Dependent parameters** — parameters whose `eval_set` expression references
  `a` / `b` / `c` are recomputed from the current sweep values.
- **Live charts** — time, 2D and 3D charts built on matplotlib.
- **Run control** — start, pause, stop and restart a measurement from the GUI.
- **Data export** — measurement results are written as CSV files to `data/`.

Entry point: [`src/quadrupole/main.py`](src/quadrupole/main.py) → `quadrupole`
script (see [`pyproject.toml`](pyproject.toml)).

## Requirements

- [uv](https://docs.astral.sh/uv/) — manages Python and the virtual environment.
- Python 3.14 (pinned in [`.python-version`](.python-version); `>=3.12` supported).
- Qt6 system libraries on Linux — see [`.devcontainer/Dockerfile`](.devcontainer/Dockerfile)
  for the full list, or install your distro's `libegl1 libgl1 libxcb-*` packages.

No manual `venv` / `pip` needed — uv creates and syncs `.venv` for you.

## Quick Start

```sh
# Clone, then from the repo root:
uv sync            # creates .venv and installs all dependencies from uv.lock
uv run quadrupole  # launch the app (uses configs/examples/default.json)
```

Try it without any hardware by using the bundled dummy config:

```sh
uv run python -m quadrupole -c configs/examples/default.json --log DEBUG
```

## Usage

### Command-line options

```sh
uv run quadrupole [-c PATH] [--log LEVEL]
```

| Option | Default | Description |
|---|---|---|
| `-c`, `--config PATH` | `./configs/examples/default.json` | Path to config file |
| `--log LEVEL` | `WARNING` | Log level: `DEBUG`, `INFO`, `WARNING`, `ERROR` |

Defined in [`src/quadrupole/main.py`](src/quadrupole/main.py) (`parse_arguments()`).
The same entry point works as `python -m quadrupole` via
[`src/quadrupole/__main__.py`](src/quadrupole/__main__.py).

### Configuration files

Configs are JSON files in [`configs/`](configs/). Only
[`configs/examples/`](configs/examples/) is committed; local configs are
git-ignored. Copy an example to get started:

```sh
cp configs/examples/default.json configs/my_config.json
uv run quadrupole -c configs/my_config.json
```

A config declares which controllers to load and their parameters
(parsed by [`src/quadrupole/config.py`](src/quadrupole/config.py)):

```json
{
    "name": "Dummy test config",
    "defaults": {
        "sweepOne": { "enabled": true, "param": "a", "min": 0, "max": 10, "steps": 11 },
        "sweepTwo": { "enabled": true, "param": "b", "min": 0, "max": 10, "steps": 11 }
    },
    "controllers": [
        {
            "type": "dummy",
            "params": [
                { "type": "dummy", "name": "Dummy 1", "default": 1, "eval_set": "a*b" },
                { "type": "dummy_out", "name": "Dummy Out 1" }
            ]
        }
    ]
}
```

| Field | Where | Description |
|---|---|---|
| `name` | top level | Human-readable config name |
| `defaults` | top level | Default sweep settings (`sweepOne`, `sweepTwo`, `delay`) |
| `controllers` | top level | List of controller entries |
| `type` | controller / param | Driver name (see [Supported Instruments](#supported-instruments)) / parameter type |
| `address` | controller | VISA resource address for the instrument (see below); legacy `ip` / `usb` / `port` keys are still accepted and converted with a warning |
| `name` | param | Parameter name shown in the GUI |
| `default`, `min`, `max`, `unit` | param | Default value, limits and unit |
| `eval_set`, `eval_get` | param | Expressions evaluated on set / get; referencing `a`, `b` or `c` marks the parameter as dependent |

Every hardware controller is addressed by a single VISA resource string
in `address`, opened through `pyvisa` / `pyvisa-py` in
[`src/quadrupole/device.py`](src/quadrupole/device.py). Examples for each
transport are in [`configs/examples/visa.json`](configs/examples/visa.json):

| Transport | Example `address` |
|---|---|
| LAN / VXI-11 | `TCPIP0::192.168.1.4::inst0::INSTR` |
| USB | `USB0::0xF4EC::0x1430::SPD3XIEC6R0683::0::INSTR` |
| GPIB | `GPIB0::1::INSTR` |
| Serial (Windows) | `ASRLCOM3::INSTR` |
| Serial (Linux) | `ASRL/dev/ttyUSB0::INSTR` |
| Raw TCP socket (Rudi Modbus TCP) | `TCPIP0::169.254.100.22::502::SOCKET` |

`afg` and `keithley` may omit `address`, in which case they fall back to
scanning USB / GPIB resources respectively (legacy behaviour).

### Sweep profiles

Sweep profiles are CSV files in [`profiles/`](profiles/). Only
[`profiles/examples/`](profiles/examples/) is committed; local profiles are
git-ignored. Copy an example to use it:

```sh
cp profiles/examples/example.csv profiles/my_profile.csv
```

The first row is a header with column names, each following row is one step:

```csv
DC,AC(pk-pk)
1,0.1
2,0.2
3,0.3
```

Select the file from the sweep widget in the GUI.

### Output and logs

- **Logs** — written to `log.txt` in the working directory (overwritten on
  each start) and mirrored to the console at the level given by `--log`.
- **Data** — measurement results are saved as CSV files in `data/`
  (git-ignored).

## Supported Instruments

Driver names (`type` in the config) and their implementations:

| Config `type` | Driver |
|---|---|
| `dummy` | [`src/quadrupole/controllers/dummyController.py`](src/quadrupole/controllers/dummyController.py) — no hardware, for testing |
| `keithley` | [`src/quadrupole/controllers/keithleyController.py`](src/quadrupole/controllers/keithleyController.py) |
| `spd` | [`src/quadrupole/controllers/spdController.py`](src/quadrupole/controllers/spdController.py) |
| `sdm` | [`src/quadrupole/controllers/sdmController.py`](src/quadrupole/controllers/sdmController.py) |
| `afg` | [`src/quadrupole/controllers/afgController.py`](src/quadrupole/controllers/afgController.py) |
| `rudi` | [`src/quadrupole/controllers/rudiController.py`](src/quadrupole/controllers/rudiController.py) |
| `impedance` | [`src/quadrupole/controllers/impedanceController.py`](src/quadrupole/controllers/impedanceController.py) |
| `fy` | [`src/quadrupole/controllers/fyController.py`](src/quadrupole/controllers/fyController.py) |
| `EuroMeasure` | [`src/quadrupole/controllers/euroController.py`](src/quadrupole/controllers/euroController.py) |
| `pressure` | [`src/quadrupole/controllers/pressureController.py`](src/quadrupole/controllers/pressureController.py) |

All drivers implement the interface in
[`src/quadrupole/controllers/controller.py`](src/quadrupole/controllers/controller.py)
(`connect()`, `adjust()`, `read()`, `enable()`) and connect through the
shared [`Device`](src/quadrupole/device.py) class in
[`src/quadrupole/device.py`](src/quadrupole/device.py), which uses
`pyvisa` with the `pyvisa-py` backend (`ResourceManager("@py")`) for
every transport — no `python-vxi11`, direct `pyserial` or `pyModbusTCP`
usage remains. The Rudi PSU's Modbus TCP protocol is spoken as raw
frames over its VISA socket resource (`TCPIP0::<ip>::502::SOCKET`).

## Development

### Project layout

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
    ├── gui.py              # main window and UI wiring
    ├── executor.py         # measurement loop, sweeps, data export
    ├── config.py           # config parsing
    ├── device.py           # shared VISA (pyvisa/pyvisa-py) device transport
    ├── controllers/        # instrument drivers
    └── ui/                 # generated Qt UI modules + .ui sources
```

### Lint and type check

```sh
uv sync --group dev   # also install dev tools (ruff, ty)
uv run ruff check src/
uv run ruff format --check src/   # or: uv run ruff format src/
uv run ty check src/
```

Code lives in [`src/quadrupole/`](src/quadrupole/) (src layout).
Debugging in VS Code: use the `Python: Quadrupole` launch configuration in
[`.vscode/launch.json`](.vscode/launch.json).

### Qt UI files

`.ui` files in [`src/quadrupole/ui/`](src/quadrupole/ui/) are compiled to
`*_*.py` with `pyside6-uic`. After editing a `.ui` file, regenerate, e.g.:

```sh
uv run pyside6-uic src/quadrupole/ui/main_window.ui -o src/quadrupole/ui/main_window.py
```

Then fix the generated `from quadrupole.* import ...` lines if needed
(the generator emits flat imports). Generated files are excluded from
ruff and ty (see [`pyproject.toml`](pyproject.toml)).

### Devcontainer

The repo ships a devcontainer ([`.devcontainer/devcontainer.json`](.devcontainer/devcontainer.json),
[`.devcontainer/Dockerfile`](.devcontainer/Dockerfile)) with Python 3.14,
Qt6 system libraries and uv preinstalled. Open the folder in VS Code and
choose *Reopen in Container*; `postCreateCommand: uv sync --group dev`
prepares the environment.

#### Devcontainer vs. host venv (isolation)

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

## Installing as a Package

```sh
uv pip install .            # into the active venv
# or
uv tool install .           # isolated tool install
uv build                    # build wheel/sdist into dist/
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ImportError` / Qt platform plugin errors on Linux | Install the Qt6 system libraries listed in [`.devcontainer/Dockerfile`](.devcontainer/Dockerfile) (`libegl1 libgl1 libxcb-*`, …) |
| `uv run` uses the wrong Python or fails after switching host/container | The `.venv` is polluted — see [Devcontainer vs. host venv](#devcontainer-vs-host-venv-isolation) and reset it |
| `Couldn't load config file` in `log.txt` | Check the path passed with `-c/--config`; the default is `./configs/examples/default.json` |
| No output / unexpected behaviour | Re-run with `--log DEBUG` and inspect `log.txt` |
