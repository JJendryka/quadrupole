# Quadrupole

Qt6 desktop app for driving lab instruments, running parameter sweeps, and
visualising results live (time / 2D / 3D charts). Instruments are described in
a JSON config; drivers live in [`src/quadrupole/controllers/`](src/quadrupole/controllers/)
and share the VISA transport in [`src/quadrupole/device.py`](src/quadrupole/device.py).

## Quick start

Requires [uv](https://docs.astral.sh/uv/) (it provides Python 3.14 and the
venv; on Linux also install the Qt6 system libs from
[`.devcontainer/Dockerfile`](.devcontainer/Dockerfile)).

```sh
uv sync            # create .venv and install dependencies
uv run quadrupole  # launch with configs/examples/default.json (dummy, no hardware)
```

## Usage

```sh
uv run quadrupole [-c PATH] [--log LEVEL] [--platform PLATFORM] [--visa-backend BACKEND]
# or: uv run python -m quadrupole ...
```

| Option | Default | Description |
|---|---|---|
| `-c`, `--config PATH` | `./configs/examples/default.json` | Config file |
| `--log LEVEL` | `WARNING` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `--platform PLATFORM` | auto-detected | Qt plugin: `windows`, `cocoa`, `xcb`, `wayland`, `offscreen`, … |
| `--visa-backend BACKEND` | `@py` (or config `visa_backend`) | PyVISA backend: `@py`, `@ivi`, `@sim`, `default`, or a VISA library path |

Defined in [`src/quadrupole/main.py`](src/quadrupole/main.py).

### Config

Copy an example and edit it (local configs are git-ignored):

```sh
cp configs/examples/default.json configs/my_config.json
uv run quadrupole -c configs/my_config.json
```

```json
{
    "name": "Dummy test config",
    "virtual_params": [{ "name": "a", "default": 0, "unit": "-" }],
    "defaults": {
        "sweepOne": { "enabled": true, "param": "a", "min": 0, "max": 10, "steps": 11 }
    },
    "controllers": [
        { "type": "dummy", "params": [{ "type": "dummy", "name": "Dummy 1", "eval_set": "a" }] }
    ]
}
```

Key fields (parsed by [`src/quadrupole/config.py`](src/quadrupole/config.py)):

| Field | Description |
|---|---|
| `virtual_params` | Software-only, sweepable parameters (any names; referenced by name in `eval_set`/`eval_get` and sweep `param`). Built-in `Delay` / `Sweep Delay` are always available. |
| `defaults` | Sweep defaults: `sweepOne`, `sweepTwo`, `delay`, `sweepDelay`, `repeat`, chart `plotType` (`lines`/`points`/`both`). |
| `controllers[].type` | Driver name (see below). |
| `controllers[].address` | VISA resource string, e.g. `TCPIP0::192.168.1.4::inst0::INSTR`, `USB0::…::INSTR`, `GPIB0::1::INSTR`, `ASRLCOM3::INSTR`, `TCPIP0::169.254.100.22::502::SOCKET`. See [`configs/examples/visa.json`](configs/examples/visa.json). |
| `params[]` | `type`, `name`, `default`, `min`/`max`, `unit`, `eval_set`/`eval_get` (`x` = input value). |
| `visa_backend` | Top-level, in `defaults`, or per-controller; CLI flag overrides all. |

Find device addresses with:

```sh
uv run pyvisa-shell --backend @py   # then: list / open 0 / query *IDN?
```

### Sweeps and profiles

Two linear sweeps (`sweepOne`, `sweepTwo`, optionally logarithmic) plus a
CSV profile selected in the GUI. Profiles live in [`profiles/`](profiles/);
the first row is a header, each following row is one step:

```csv
DC,AC(pk-pk)
1,0.1
2,0.2
```

Repeat a sweep/profile via the GUI spinbox or `"defaults": { "repeat": 3 }`
(`"infinity"` / `0` / `null` = run until stopped).

Logs go to `log.txt`; measurement data is written as CSV to `data/`.

## Supported instruments

Auto-discovered from [`src/quadrupole/controllers/`](src/quadrupole/controllers/)
by [`discover_controllers()`](src/quadrupole/controllers/__init__.py:22) — adding a
`*Controller.py` file is enough.

| Config `type` | Driver |
|---|---|
| `dummy` | [`dummyController.py`](src/quadrupole/controllers/dummyController.py) (no hardware) |
| `keithley` | [`keithleyController.py`](src/quadrupole/controllers/keithleyController.py) |
| `spd` | [`spdController.py`](src/quadrupole/controllers/spdController.py) |
| `sdm` | [`sdmController.py`](src/quadrupole/controllers/sdmController.py) |
| `afg` | [`afgController.py`](src/quadrupole/controllers/afgController.py) |
| `sdg` | [`sdgController.py`](src/quadrupole/controllers/sdgController.py) |
| `rudi` | [`rudiController.py`](src/quadrupole/controllers/rudiController.py) |
| `impedance` | [`impedanceController.py`](src/quadrupole/controllers/impedanceController.py) |
| `fy` | [`fyController.py`](src/quadrupole/controllers/fyController.py) |
| `EuroMeasure` | [`euroController.py`](src/quadrupole/controllers/euroController.py) |
| `pressure` | [`pressureController.py`](src/quadrupole/controllers/pressureController.py) |

## Development

```sh
uv sync --group dev
uv run ruff check src/ && uv run ruff format --check src/ && uv run ty check src/
```

Layout: [`src/quadrupole/main.py`](src/quadrupole/main.py) (entry point),
[`gui.py`](src/quadrupole/gui.py), [`executor.py`](src/quadrupole/executor.py)
(measurement loop), [`config.py`](src/quadrupole/config.py),
[`device.py`](src/quadrupole/device.py), `controllers/`, `ui/` (generated
from `.ui` files with `pyside6-uic`, excluded from lint/type checks).
A devcontainer with Python, Qt6 libs and uv is in
[`.devcontainer/`](.devcontainer/); headless smoke test:
`uv run quadrupole --platform offscreen`.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Qt platform plugin / display errors on Linux | Install Qt6 libs from [`.devcontainer/Dockerfile`](.devcontainer/Dockerfile); rebuild the devcontainer if display forwarding fails. |
| Wrong Qt plugin for the OS (e.g. `xcb` on Windows) | Unset `QT_QPA_PLATFORM` or pass `--platform windows` / `cocoa` / `offscreen`. |
| USB device not found on Windows | Install a WinUSB driver via [Zadig](https://zadig.akeo.ie/), or use `--visa-backend @ivi`. |
| GPIB not found on Windows | `gpib-ctypes` is Linux-only; use NI-VISA (`--visa-backend @ivi`). |
| Config not loaded / unexpected behaviour | Check `-c` path; re-run with `--log DEBUG` and inspect `log.txt`. |
