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
    - [Finding device addresses (pyvisa-shell)](#finding-device-addresses-pyvisa-shell)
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
  [`src/quadrupole/device.py`](src/quadrupole/device.py) (`pyvisa`, with a
  selectable backend — default `pyvisa-py`, `ResourceManager("@py")`) using
  a VISA resource `address` per controller (LAN/VXI-11, USB, GPIB,
  serial/ASRL or raw TCP socket).
- **Sweeps** — two linear sweeps (`sweepOne`, `sweepTwo`) plus a file-based
  sweep from a CSV profile, with optional logarithmic spacing. Any
  sweep/profile can be repeated `n` times or indefinitely (`repeat`).
- **Virtual parameters** — software-only parameters declared in the config
  (`virtual_params`); any number can be declared with custom names, and
  parameters whose `eval_set` / `eval_get` expression references one of
  them are recomputed from the current sweep values.
- **Live charts** — time, 2D and 3D charts built on matplotlib. The time
  and 2D charts can show **lines**, **points** or **both** (per-chart
  *Plot type* selector, or `plotType` config default).
- **Run control** — start, pause, stop and restart a measurement from the GUI.
- **Data export** — measurement results are written as CSV files to `data/`.

Entry point: [`src/quadrupole/main.py`](src/quadrupole/main.py) → `quadrupole`
script (see [`pyproject.toml`](pyproject.toml)).

## Requirements

- [uv](https://docs.astral.sh/uv/) — manages Python and the virtual environment.
  On Windows install it with PowerShell:
  `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
  (or `winget install astral-sh.uv`).
- Python 3.14 (pinned in [`.python-version`](.python-version); `>=3.12` supported).
  uv downloads and manages it automatically — no separate Python install needed.
- Qt6 system libraries on Linux only — see [`.devcontainer/Dockerfile`](.devcontainer/Dockerfile)
  for the full list, or install your distro's `libegl1 libgl1 libxcb-*` packages.
  On Windows and macOS, PySide6 ships its own Qt libraries in the wheel, so
  nothing extra is needed.

No manual `venv` / `pip` needed — uv creates and syncs `.venv` for you
(`.venv\Scripts\python.exe` on Windows, `.venv/bin/python` on Linux/macOS).

## Quick Start

```sh
# Clone, then from the repo root (same commands on Linux, macOS and Windows
# PowerShell / cmd):
uv sync            # creates .venv and installs all dependencies from uv.lock
uv run quadrupole  # launch the app (uses configs/examples/default.json)
```

Try it without any hardware by using the bundled dummy config:

```sh
uv run python -m quadrupole -c configs/examples/default.json --log DEBUG
```

On Windows the app uses the native Qt `windows` plugin — no `DISPLAY`,
`WAYLAND_DISPLAY` or `XAUTHORITY` is needed (those are Linux-only).
On macOS it uses the `cocoa` plugin. See
[`ensure_qt_platform()`](src/quadrupole/main.py) and
[`check_display_available()`](src/quadrupole/main.py).

## Usage

### Command-line options

```sh
uv run quadrupole [-c PATH] [--log LEVEL] [--platform PLATFORM] [--visa-backend BACKEND]
```

| Option | Default | Description |
|---|---|---|
| `-c`, `--config PATH` | `./configs/examples/default.json` | Path to config file |
| `--log LEVEL` | `WARNING` | Log level: `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `--platform PLATFORM` | auto (Qt auto-detect: `windows` on Windows, `cocoa` on macOS, `wayland` when `WAYLAND_DISPLAY` is set else `xcb` on Linux) | Qt platform plugin: `windows`, `cocoa`, `xcb`, `wayland`, `offscreen`, … Overrides `QT_QPA_PLATFORM` |
| `--visa-backend BACKEND` (aliases `--backend`, `--pyvisa-backend`) | `@py` (or the config `visa_backend` when set) | PyVISA backend passed to `pyvisa.ResourceManager`: `@py` (pyvisa-py, pure Python), `@ivi` (NI-VISA / system VISA), `@sim` (pyvisa-sim), `""`/`default` (PyVISA system default), or a path to a VISA shared library. Aliases `pyvisa-py`, `ivi`/`ni-visa`, `sim`/`pyvisa-sim` also work. Overrides the config `visa_backend` (see below) |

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
    "virtual_params": [
        { "name": "a", "default": 0, "unit": "-" },
        { "name": "b", "default": 0, "unit": "-" }
    ],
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
| `visa_backend` | top level / `defaults` / controller | PyVISA backend for the instrument(s) (see [VISA backend](#visa-backend-selecting-the-pyvisa-backend)): `@py` (default), `@ivi`, `@sim`, `""`/`default`, or a VISA library path. Aliases `visaBackend`, `backend`, `pyvisa_backend` also work. A per-controller value overrides the top-level one; the `--visa-backend` CLI flag overrides both |
| `virtual_params` | top level | List of virtual (software-only) parameters — any number, with custom names (see below) |
| `defaults` | top level | Default sweep settings (`sweepOne`, `sweepTwo`, `delay`, `sweepDelay`, `repeat`, `timeChart`/`twoDChart` `plotType`) |
| `controllers` | top level | List of controller entries |
| `type` | controller / param | Driver name (see [Supported Instruments](#supported-instruments)) / parameter type |
| `address` | controller | VISA resource address for the instrument (see below); legacy `ip` / `usb` / `port` keys are still accepted and converted with a warning |
| `name` | param | Parameter name shown in the GUI |
| `default`, `min`, `max`, `unit` | param | Default value, limits and unit |
| `eval_set`, `eval_get` | param | Expressions evaluated on set / get (`x` is the input value); referencing a virtual parameter by name marks the parameter as dependent |

#### Virtual parameters

Virtual parameters are editable, sweepable parameters with no hardware
behind them. They replace the former fixed `a` / `b` / `c` / `d` slots:
declare as many as needed, with any names, in `virtual_params`:

```json
"virtual_params": [
    { "name": "freq", "label": "Frequency", "default": 1000, "unit": "Hz" },
    { "name": "amp", "default": 1, "unit": "Vpp" },
    { "name": "temp", "default": 20, "unit": "°C", "min": 0, "max": 100 }
]
```

| Field | Description |
|---|---|
| `name` | Identifier used in `eval_set` / `eval_get` expressions, sweep `param` fields and file-sweep headers — must be a valid Python identifier (not `x`, `Delay` or `Sweep Delay`) |
| `label` | Optional human-readable name shown in the GUI instead of `name` |
| `default` | Initial value (falls back to a numeric `defaults[name]`, then `0`) |
| `unit`, `min`, `max`, `editable` | Unit (default `"-"`), limits and editability (default `true`) |

Short forms are also accepted: `"virtual_params": ["a", "b"]` or
`"virtual_params": {"a": 0, "b": {"default": 1, "unit": "V"}}`.
Legacy `"uses_a": true` .. `"uses_d": true` keys still work (with a
deprecation warning) and add the corresponding `a` .. `d` parameter.
With custom names, reference them by name everywhere, e.g.
`"eval_set": "freq*amp"` and `"param": "freq"` in the sweep defaults.

Two built-in editable delay parameters are always available in the GUI
(and in the recorded data): `Delay` is the per-step pause before every
measurement (default from `defaults.delay`, or `0.1`), and `Sweep Delay`
is an additional pause before each 1D sweep — at the start of a
measurement and between the inner sweeps of a 2D sweep — so the first
value of each sweep can settle (default from `defaults.sweepDelay`, or
`0`, i.e. disabled). Both can also be changed live in the parameter dock.

Every hardware controller is addressed by a single VISA resource string
in `address`, opened through `pyvisa` in
[`src/quadrupole/device.py`](src/quadrupole/device.py) with the selected
VISA backend (see below). Examples for each transport are in
[`configs/examples/visa.json`](configs/examples/visa.json):

| Transport | Example `address` |
|---|---|
| LAN / VXI-11 | `TCPIP0::192.168.1.4::inst0::INSTR` |
| USB | `USB0::0xF4EC::0x1430::SPD3XIEC6R0683::0::INSTR` |
| GPIB | `GPIB0::1::INSTR` |
| Serial (Windows) | `ASRLCOM3::INSTR` |
| Serial (Linux) | `ASRL/dev/ttyUSB0::INSTR` |
| Raw TCP socket (Rudi Modbus TCP) | `TCPIP0::169.254.100.22::502::SOCKET` |

Every controller requires an explicit `address`; there is no
auto-discovery / scanning fallback. Use the `pyvisa-shell` workflow below
to find the address for your instrument.

#### VISA backend (selecting the PyVISA backend)

Every instrument is opened with `pyvisa.ResourceManager(<backend>)` in
[`src/quadrupole/device.py`](src/quadrupole/device.py). Which backend is
used can be selected in three places, in decreasing precedence:

1. **CLI flag** — `--visa-backend BACKEND` (aliases `--backend`,
   `--pyvisa-backend`), e.g. `uv run quadrupole --visa-backend @ivi`.
2. **Per-controller config** — `"visa_backend": "@ivi"` on a single
   controller entry.
3. **Top-level / `defaults` config** — `"visa_backend": "@ivi"` at the
   top level of the config (or inside `defaults`).

When nothing is set, the default is `@py` (the pure-Python `pyvisa-py`
backend, the historical behaviour).

| Backend value | Meaning |
|---|---|
| `@py` (default) | `pyvisa-py` — pure Python; implements LAN/VXI-11, USB, GPIB (Linux only, via `gpib-ctypes`), serial/ASRL and raw sockets |
| `@ivi` | NI-VISA / system VISA library (requires NI-VISA installed) |
| `@sim` | `pyvisa-sim` — simulated backend (no hardware) |
| `""` or `default` | PyVISA system default (NI-VISA when installed) |
| `/path/to/libvisa.so` (or `.dll`) | Explicit VISA shared-library path |
| `@name` | Any other installed PyVISA backend named `name` |

Friendly aliases are also accepted: `pyvisa-py` → `@py`,
`ivi` / `ni-visa` → `@ivi`, `sim` / `pyvisa-sim` → `@sim`.
Config key aliases `visaBackend`, `backend` and `pyvisa_backend` work
the same as `visa_backend`.

**Windows notes:** serial devices appear as `ASRLCOM3::INSTR` (COM ports,
see Device Manager), USB devices need a libusbK/WinUSB driver (e.g. via
[Zadig](https://zadig.akeo.ie/)) for `pyusb` to see them, and GPIB needs
NI-VISA (`@ivi`) because `gpib-ctypes` / linux-gpib only exists on Linux
(see the `sys_platform == 'linux'` marker in [`pyproject.toml`](pyproject.toml)).
LAN/VXI-11 and raw sockets work on every OS with the default `@py` backend.

```json
{
    "name": "Example with NI-VISA",
    "visa_backend": "@ivi",
    "controllers": [
        {
            "type": "spd",
            "address": "TCPIP0::192.168.1.4::inst0::INSTR",
            "visa_backend": "@py",
            "params": [ { "type": "voltage", "channel": 1, "name": "Voltage 1" } ]
        }
    ]
}
```

In this example every controller uses `@ivi` except the SPD, which
overrides it with `@py`; `--visa-backend @sim` on the command line
would override both.

#### Finding device addresses (`pyvisa-shell`)

Use the interactive PyVISA shell shipped with `pyvisa` to list the VISA
resources visible on the machine and copy the exact string into `address`
in your config. Run it from the repo root (after `uv sync`, so the project
venv provides `pyvisa-shell`):

```sh
uv run pyvisa-shell --backend @py
```

`--backend @py` matches the app's default backend (`ResourceManager("@py")`
in [`src/quadrupole/device.py`](src/quadrupole/device.py)); the shell
defaults to the NI-VISA (`ivi`) backend, which would not see the same
devices. If you run the app with a different backend (e.g.
`--visa-backend @ivi`), pass the same value here
(`pyvisa-shell --backend @ivi`) so both see the same devices.

Inside the shell:

```
(visa) list
(visa) open 0
(visa) query *IDN?
(visa) exit
```

- `list` — list all connected resources (USB, GPIB and serial `ASRL…`
  devices show up here). Copy the printed resource string verbatim into
  the controller's `address`, e.g. `USB0::0xF4EC::0x1430::…::0::INSTR`.
- `open <n>` / `open <address>` — open a resource by list index or by
  address string, then `query *IDN?` to verify it answers and identify
  which instrument it is. `help` lists all shell commands.
- LAN / VXI-11 and raw-socket devices are not reliably auto-discovered by
  `list` (pyvisa-py only scans the default network interface). For those,
  open the address directly with the instrument's IP, e.g.
  `open TCPIP0::192.168.1.4::inst0::INSTR` (or
  `TCPIP0::169.254.100.22::502::SOCKET` for the Rudi PSU), then
  `query *IDN?`.

Quick non-interactive equivalent (same backend, same result as `list`):

```sh
uv run python -c "import pyvisa; print(pyvisa.ResourceManager('@py').list_resources())"
```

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

#### Repeating a sweep/profile

The same sweep/profile configuration can be repeated `n` times or
indefinitely. Set it in the sweep widget (**Repeat:** spinbox, or
**Infinite (∞)** to repeat until stopped manually) or as a config
default:

```json
"defaults": {
    "repeat": 3
}
```

Accepted forms: `3` (run 3 times in total), `{"count": 3}`,
`"infinity"` / `{"infinite": true}` / `null` / `0` (run forever).
`1` (the default when absent) runs once, as before. Each repetition
replays the same sweep/profile values, is written to its own CSV
file in `data/`, and the progress bar counts through all repetitions
(or shows progress within the current cycle when infinite).

#### Plot types (time and 2D charts)

The time and 2D charts can show **lines**, **points** or **both**.
Switch live with the *Plot type* selector in each chart's side panel,
or set a config default:

```json
"defaults": {
    "timeChart": { "plotType": "lines" },
    "twoDChart": { "plotType": "points" }
}
```

Accepted values: `"lines"`, `"points"`, `"both"` (aliases `"line"`,
`"scatter"`, `"lines+points"` also work). A global
`"plotType": "both"` in `defaults` applies to both charts unless
overridden per chart. Defaults when absent: time chart `lines`,
2D chart `points`.

### Output and logs

- **Logs** — written to `log.txt` in the working directory (overwritten on
  each start) and mirrored to the console at the level given by `--log`.
- **Data** — measurement results are saved as CSV files in `data/`
  (git-ignored).

## Supported Instruments

Controllers are discovered automatically from
[`src/quadrupole/controllers/`](src/quadrupole/controllers/) by
[`discover_controllers()`](src/quadrupole/controllers/__init__.py) — no
manual registration is needed; adding a new `*Controller.py` file there
is enough. Modules or classes that fail to import or register, config
entries that fail to parse, and controllers whose `parseConfig()` fails
are logged and omitted, so one broken driver cannot take down the others.

Driver names (`type` in the config) and their implementations:

| Config `type` | Driver |
|---|---|
| `dummy` | [`src/quadrupole/controllers/dummyController.py`](src/quadrupole/controllers/dummyController.py) — no hardware, for testing |
| `keithley` | [`src/quadrupole/controllers/keithleyController.py`](src/quadrupole/controllers/keithleyController.py) |
| `spd` | [`src/quadrupole/controllers/spdController.py`](src/quadrupole/controllers/spdController.py) |
| `sdm` | [`src/quadrupole/controllers/sdmController.py`](src/quadrupole/controllers/sdmController.py) |
| `afg` | [`src/quadrupole/controllers/afgController.py`](src/quadrupole/controllers/afgController.py) |
| `sdg` | [`src/quadrupole/controllers/sdgController.py`](src/quadrupole/controllers/sdgController.py) — Siglent SDG series (frequency / amplitude / offset per channel, waveform via `waveformOne` / `waveformTwo` config keys) |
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

#### Devcontainer GUI (Wayland / X11 forwarding)

The Qt GUI runs inside the container and displays on the host.
[`.devcontainer/devcontainer.json`](.devcontainer/devcontainer.json) wires
this up automatically. `QT_QPA_PLATFORM` is deliberately **not** forced:
Qt auto-detects the platform and falls back between plugins, so the
working path is used on both Wayland and X11 hosts.

| Piece | What it does |
|---|---|
| VS Code `WAYLAND_DISPLAY` (`vscode-wayland-*.sock` proxy, injected automatically) | Preferred path on Wayland hosts: the Wayland plugin (with `libwayland-cursor0`, see Dockerfile) connects through VS Code's proxy to the host compositor — no X11 cookie needed |
| `DISPLAY=${localEnv:DISPLAY}` + `/tmp/.X11-unix` mount | Fallback X11 path: passes the host X socket into the container for the `xcb` plugin (via XWayland on Wayland hosts) when Wayland is unavailable |
| `~/.Xauthority` → `/root/.Xauthority` bind mount (+ `initializeCommand`) | Passes the MIT-MAGIC-COOKIE the X server requires for the `xcb` fallback; without it you get `Authorization required, but no authorization protocol specified` / `could not connect to display :1`. `initializeCommand` (runs on the host) ensures the file exists, copies a real XWayland cookie from `/run/user/<uid>/.mutter-Xwaylandauth.*` / `xauth_*` when `~/.Xauthority` is empty, and best-effort runs `xhost +local:root` |
| `QT_X11_NO_MITSHM=1` | Disables MIT-SHM, which is unreliable across the container boundary |

After changing the Dockerfile or devcontainer, **rebuild the container**
(*Reopen in Container* → *Rebuild Container*) so the new libraries,
mounts and `initializeCommand` take effect. Rebuilding also drops a
stale `QT_QPA_PLATFORM=xcb` from older containers — if you still see
`Could not load the Qt platform plugin "wayland"` followed by an `xcb`
auth failure, your container predates this setup.

Fallback if the `xcb` cookie is stale or the mount is missing: run this
on the **host** (outside the container) to allow local root access, then
retry (the devcontainer's `initializeCommand` already does this
automatically on rebuild when `xhost` is installed on the host):

```sh
xhost +local:root
```

Headless smoke test (no display needed):

```sh
QT_QPA_PLATFORM=offscreen uv run quadrupole --platform offscreen
```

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
| `Could not load the Qt platform plugin "wayland"` + `Authorization required…` / `could not connect to display :1` | Stale container forcing `QT_QPA_PLATFORM=xcb` (or missing `libwayland-cursor0` / `libxcb-cursor0`). Rebuild the container — `QT_QPA_PLATFORM` is no longer forced, so Qt uses the VS Code Wayland proxy (`WAYLAND_DISPLAY`) and only falls back to `xcb` when Wayland is unavailable |
| `could not connect to display :1` / `Authorization required, but no authorization protocol specified` (with `--platform xcb`) | Missing X11 auth cookie on the `xcb` fallback path (empty `~/.Xauthority` on Wayland hosts). Rebuild the container so `initializeCommand` copies the XWayland cookie / runs `xhost +local:root` on the host. Fallback on the host: `xhost +local:root`. Or just use the default Wayland path (no `--platform`) |
| `xcb-cursor0 or libxcb-cursor0 is needed` | Misleading Qt hint printed whenever the xcb plugin fails to connect; `libxcb-cursor0` is already in the Dockerfile. The real cause is usually the missing Xauthority cookie above |
| `error: no display available (DISPLAY and WAYLAND_DISPLAY are both unset)` on Windows | Fixed: the check is Linux-only now (Windows uses the native `windows` plugin, macOS `cocoa`). If you still see it, you are on an old build — update, or run with `--platform offscreen` for headless testing |
| `Could not load the Qt platform plugin "xcb"` / `"wayland"` on Windows (or `"windows"` on Linux) | `QT_QPA_PLATFORM` / `--platform` names a plugin that does not exist on this OS (e.g. leaked from a Linux devcontainer). Unset `QT_QPA_PLATFORM` or pass `--platform windows` (Windows), `--platform cocoa` (macOS) or `--platform offscreen` (headless) |
| USB device not found on Windows with `@py` | Install a libusbK/WinUSB driver via [Zadig](https://zadig.akeo.ie/) for that device, or use NI-VISA (`--visa-backend @ivi`) if installed |
| GPIB device not found on Windows with `@py` | Expected: `gpib-ctypes` is Linux-only. Install NI-VISA and use `--visa-backend @ivi` (or `"visa_backend": "@ivi"` in the config) |
| `uv run` uses the wrong Python or fails after switching host/container | The `.venv` is polluted — see [Devcontainer vs. host venv](#devcontainer-vs-host-venv-isolation) and reset it |
| `Couldn't load config file` in `log.txt` | Check the path passed with `-c/--config`; the default is `./configs/examples/default.json` |
| No output / unexpected behaviour | Re-run with `--log DEBUG` and inspect `log.txt` |
