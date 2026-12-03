"""Application entry point for the quadrupole measurement software."""

from __future__ import annotations

import argparse
import logging
import os
import pathlib
import sys

from PySide6.QtWidgets import QApplication

from quadrupole.config import Config
from quadrupole.gui import Main


class CustomFormatter(logging.Formatter):
    grey = "\x1b[38;20m"
    yellow = "\x1b[33;20m"
    red = "\x1b[31;20m"
    bold_red = "\x1b[31;1m"
    reset = "\x1b[0m"
    format = "[%(asctime)s.%(msecs)03d][%(filename)s][%(levelname)s] %(message)s"
    FORMATS = {
        logging.DEBUG: grey + format + reset,
        logging.INFO: grey + format + reset,
        logging.WARNING: yellow + format + reset,
        logging.ERROR: red + format + reset,
        logging.CRITICAL: bold_red + format + reset,
    }

    def format(self, record):
        log_fmt = self.FORMATS.get(record.levelno)
        formatter = logging.Formatter(log_fmt, datefmt="%I:%M:%S")
        return formatter.format(record)


def setup_logging(level: str) -> None:
    numeric_level = getattr(logging, level.upper(), logging.WARNING)
    logging.basicConfig(level=logging.DEBUG, filename="log.txt", filemode="w")
    logging.getLogger("matplotlib").setLevel(logging.WARNING)
    logging.getLogger("pyvisa").setLevel(logging.WARNING)
    console = logging.StreamHandler()
    console.setLevel(numeric_level)
    console.setFormatter(CustomFormatter())
    logging.getLogger("").addHandler(console)


def load_config(filename: pathlib.Path, visa_backend: str | None = None) -> Config:
    return Config(filename, visa_backend=visa_backend)


def ensure_qt_platform(platform: str | None = None) -> None:
    """Select a Qt platform plugin before QApplication is created.

    Only an explicit ``--platform`` argument (or a pre-set
    ``QT_QPA_PLATFORM`` in the environment) is honoured. Otherwise
    ``QT_QPA_PLATFORM`` is left unset so Qt auto-detects the platform and
    falls back between plugins: in the devcontainer VS Code injects
    ``WAYLAND_DISPLAY`` pointing at its ``vscode-wayland-*.sock`` proxy
    to the host compositor, and the Wayland plugin (with
    ``libwayland-cursor0`` installed) connects through it without any
    X11 auth cookie. If Wayland is unavailable Qt falls back to ``xcb``
    via ``DISPLAY``. Forcing ``xcb`` here would disable that working
    Wayland path and fail with 'Authorization required, but no
    authorization protocol specified' / 'could not connect to display'
    whenever the mounted ``XAUTHORITY`` file is empty (e.g. on Wayland
    hosts where ``~/.Xauthority`` does not exist).

    Also auto-detect XAUTHORITY so the X server's MIT-MAGIC-COOKIE
    check passes on the xcb fallback path when running as root.
    """
    if platform:
        os.environ["QT_QPA_PLATFORM"] = platform
    # else: leave QT_QPA_PLATFORM unset — Qt tries Wayland when
    # WAYLAND_DISPLAY is set and falls back to xcb via DISPLAY.

    if not os.environ.get("XAUTHORITY"):
        default_xauthority = pathlib.Path.home() / ".Xauthority"
        if default_xauthority.is_file():
            os.environ["XAUTHORITY"] = str(default_xauthority)


def _xauthority_is_empty() -> bool:
    """Return True when XAUTHORITY points at a missing or empty file."""
    xauthority = os.environ.get("XAUTHORITY")
    if not xauthority:
        return True
    try:
        return pathlib.Path(xauthority).stat().st_size == 0
    except OSError:
        return True


def check_display_available() -> None:
    """Fail early with an actionable message when no display is reachable."""
    if os.environ.get("QT_QPA_PLATFORM") in {"offscreen", "minimal", "linuxfb", "vnc"}:
        return
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        print(
            "error: no display available (DISPLAY and WAYLAND_DISPLAY are both unset).\n"
            "The Qt GUI needs an X11 or Wayland display.\n"
            "In the devcontainer, VS Code forwards the host display automatically;\n"
            "rebuild the container if it was created before the display fixes in\n"
            ".devcontainer/devcontainer.json. For headless testing use:\n"
            "QT_QPA_PLATFORM=offscreen uv run quadrupole\n"
            "or: uv run quadrupole --platform offscreen",
            file=sys.stderr,
        )
        raise SystemExit(2)
    # Warn (do not fail) when Qt will use the xcb path but the Xauthority
    # cookie is missing: Qt is about to abort with 'Authorization
    # required...' / 'could not connect to display'. The Wayland path
    # needs no cookie, so only warn when xcb is actually selected —
    # either explicitly via QT_QPA_PLATFORM/--platform, or implicitly
    # because no Wayland display is available for Qt to fall back to.
    platform = os.environ.get("QT_QPA_PLATFORM")
    uses_xcb = platform == "xcb" or (not platform and not os.environ.get("WAYLAND_DISPLAY"))
    if uses_xcb and _xauthority_is_empty():
        print(
            "warning: XAUTHORITY is missing or empty;\n"
            "the xcb plugin will likely fail with 'Authorization required, but no "
            "authorization protocol specified'.\n"
            "If QT_QPA_PLATFORM=xcb comes from an older devcontainer, rebuild the "
            "container\n"
            "(it no longer forces xcb, so Qt uses the Wayland proxy instead), or "
            "run now with\n"
            "`uv run quadrupole --platform wayland` (or `env -u QT_QPA_PLATFORM uv "
            "run quadrupole`).\n"
            "On the host (outside the container) `xhost +local:root` also allows "
            "the xcb path.\n"
            "For headless testing use: uv run quadrupole --platform offscreen",
            file=sys.stderr,
        )


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Measurement Automation Software")
    parser.add_argument(
        "-c",
        "--config",
        dest="config",
        metavar="PATH",
        type=pathlib.Path,
        default=pathlib.Path("./configs/examples/default.json"),
        help="Path to config file",
    )
    parser.add_argument(
        "--log",
        metavar="LEVEL",
        dest="level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default="WARNING",
        help="Set log level",
    )
    parser.add_argument(
        "--platform",
        metavar="PLATFORM",
        dest="platform",
        default=None,
        help=(
            "Qt platform plugin to use (e.g. xcb, wayland, offscreen). "
            "Overrides QT_QPA_PLATFORM. Default: Qt auto-detect "
            "(wayland when WAYLAND_DISPLAY is set, else xcb)."
        ),
    )
    parser.add_argument(
        "--visa-backend",
        "--backend",
        "--pyvisa-backend",
        metavar="BACKEND",
        dest="visa_backend",
        default=None,
        help=(
            "PyVISA backend used to open every instrument "
            "(passed to pyvisa.ResourceManager). Examples: "
            "'@py' (pyvisa-py, pure Python; default), '@ivi' "
            "(NI-VISA / system VISA library), '@sim' (pyvisa-sim), "
            "'' or 'default' (PyVISA system default), or a path to "
            "a VISA shared library. Friendly aliases 'pyvisa-py', "
            "'ivi'/'ni-visa' and 'sim'/'pyvisa-sim' are also "
            "accepted. Overrides the 'visa_backend' config key "
            "(top-level, 'defaults', or per-controller). "
            "Default: '@py' (or the config value when set)."
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_arguments(argv)
    ensure_qt_platform(args.platform)
    check_display_available()
    setup_logging(args.level)
    config = load_config(args.config, visa_backend=args.visa_backend)
    app = QApplication(sys.argv)
    window = Main(config)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
