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


def _is_windows() -> bool:
    return sys.platform == "win32"


def _is_macos() -> bool:
    return sys.platform == "darwin"


def _is_linux() -> bool:
    return sys.platform.startswith("linux")


def _supports_ansi_color(stream) -> bool:
    """Return True when *stream* can render ANSI colour codes.

    Honours ``NO_COLOR`` (https://no-color.org) and ``TERM=dumb`` on
    every platform. On Windows the legacy ``cmd.exe`` console does not
    interpret ANSI escapes unless virtual-terminal processing is
    enabled, so try to enable it (Windows 10+) and fall back to plain
    text when that fails. Windows Terminal, ANSICON and ConEmu set
    environment variables that indicate VT support.
    """
    if os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("TERM") == "dumb":
        return False
    try:
        if not stream.isatty():
            return False
    except Exception:
        return False
    if not _is_windows():
        return True
    # Windows: VT processing is available on Windows 10+ but must be
    # enabled per-console. Terminals that already support it advertise
    # themselves via these variables.
    if any(os.environ.get(name) for name in ("WT_SESSION", "ANSICON", "ConEmuANSI", "TERM")):
        return True
    try:
        import ctypes

        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return False
        kernel32 = windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        if handle in (None, -1):
            return False
        mode = ctypes.c_ulong()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        enable_virtual_terminal_processing = 0x0004
        return bool(kernel32.SetConsoleMode(handle, mode.value | enable_virtual_terminal_processing))
    except Exception:
        return False


class CustomFormatter(logging.Formatter):
    grey = "\x1b[38;20m"
    yellow = "\x1b[33;20m"
    red = "\x1b[31;20m"
    bold_red = "\x1b[31;1m"
    reset = "\x1b[0m"
    fmt = "[%(asctime)s.%(msecs)03d][%(filename)s][%(levelname)s] %(message)s"
    FORMATS = {
        logging.DEBUG: grey + fmt + reset,
        logging.INFO: grey + fmt + reset,
        logging.WARNING: yellow + fmt + reset,
        logging.ERROR: red + fmt + reset,
        logging.CRITICAL: bold_red + fmt + reset,
    }
    PLAIN_FORMATS = {
        logging.DEBUG: fmt,
        logging.INFO: fmt,
        logging.WARNING: fmt,
        logging.ERROR: fmt,
        logging.CRITICAL: fmt,
    }

    def __init__(self, use_color: bool = True, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.use_color = use_color

    def format(self, record):
        formats = self.FORMATS if self.use_color else self.PLAIN_FORMATS
        log_fmt = formats.get(record.levelno, self.fmt)
        formatter = logging.Formatter(log_fmt, datefmt="%I:%M:%S")
        return formatter.format(record)


def setup_logging(level: str) -> None:
    numeric_level = getattr(logging, level.upper(), logging.WARNING)
    logging.basicConfig(level=logging.DEBUG, filename="log.txt", filemode="w", encoding="utf-8")
    logging.getLogger("matplotlib").setLevel(logging.WARNING)
    logging.getLogger("pyvisa").setLevel(logging.WARNING)
    console = logging.StreamHandler()
    console.setLevel(numeric_level)
    console.setFormatter(CustomFormatter(use_color=_supports_ansi_color(console.stream)))
    logging.getLogger("").addHandler(console)


def load_config(filename: pathlib.Path, visa_backend: str | None = None) -> Config:
    return Config(filename, visa_backend=visa_backend)


#: Qt platform plugins that need no display server on any OS.
_HEADLESS_QT_PLATFORMS = frozenset({"offscreen", "minimal", "linuxfb", "vnc"})

#: Qt platform plugins that only exist on Linux.
_LINUX_ONLY_QT_PLATFORMS = frozenset({"xcb", "wayland", "linuxfb", "eglfs", "drm", "kms"})

#: Qt platform plugins that only exist on Windows / macOS.
_WINDOWS_ONLY_QT_PLATFORMS = frozenset({"windows"})
_MACOS_ONLY_QT_PLATFORMS = frozenset({"cocoa"})


def _default_qt_platform_help() -> str:
    """Human-readable default Qt platform for the current OS (for --help)."""
    if _is_windows():
        return "windows"
    if _is_macos():
        return "cocoa"
    return "wayland when WAYLAND_DISPLAY is set, else xcb"


def ensure_qt_platform(platform: str | None = None) -> None:
    """Select a Qt platform plugin before QApplication is created.

    Only an explicit ``--platform`` argument (or a pre-set
    ``QT_QPA_PLATFORM`` in the environment) is honoured. Otherwise
    ``QT_QPA_PLATFORM`` is left unset so Qt auto-detects the platform
    plugin for the current OS:

    - **Windows**: the ``windows`` plugin (no ``DISPLAY`` /
      ``WAYLAND_DISPLAY`` / ``XAUTHORITY`` needed).
    - **macOS**: the ``cocoa`` plugin (no ``DISPLAY`` needed).
    - **Linux**: Qt tries Wayland when ``WAYLAND_DISPLAY`` is set and
      falls back to ``xcb`` via ``DISPLAY``. In the devcontainer VS Code
      injects ``WAYLAND_DISPLAY`` pointing at its
      ``vscode-wayland-*.sock`` proxy to the host compositor, and the
      Wayland plugin (with ``libwayland-cursor0`` installed) connects
      through it without any X11 auth cookie. If Wayland is unavailable
      Qt falls back to ``xcb`` via ``DISPLAY``. Forcing ``xcb`` here
      would disable that working Wayland path and fail with
      'Authorization required, but no authorization protocol specified'
      / 'could not connect to display' whenever the mounted
      ``XAUTHORITY`` file is empty (e.g. on Wayland hosts where
      ``~/.Xauthority`` does not exist).

    On Linux, also auto-detect ``XAUTHORITY`` so the X server's
    MIT-MAGIC-COOKIE check passes on the xcb fallback path when
    running as root. This is a no-op on Windows/macOS, where
    ``XAUTHORITY`` is meaningless.
    """
    if platform:
        os.environ["QT_QPA_PLATFORM"] = platform
    # else: leave QT_QPA_PLATFORM unset — Qt auto-detects the native
    # plugin (windows / cocoa / wayland-then-xcb on Linux).

    selected = os.environ.get("QT_QPA_PLATFORM")
    if selected:
        # Warn early when a plugin that cannot exist on this OS was
        # requested (e.g. QT_QPA_PLATFORM=xcb leaked from a Linux
        # devcontainer into a Windows shell, or vice versa). Qt would
        # otherwise abort with a cryptic "could not load plugin" error.
        if _is_windows() and selected in _LINUX_ONLY_QT_PLATFORMS:
            print(
                f"warning: QT_QPA_PLATFORM={selected!r} is a Linux-only Qt plugin "
                "and will not load on Windows (use 'windows' or 'offscreen'). "
                "Unset QT_QPA_PLATFORM or pass --platform windows.",
                file=sys.stderr,
            )
        elif _is_macos() and selected in _LINUX_ONLY_QT_PLATFORMS | _WINDOWS_ONLY_QT_PLATFORMS:
            print(
                f"warning: QT_QPA_PLATFORM={selected!r} is not a macOS Qt plugin "
                "and will not load on macOS (use 'cocoa' or 'offscreen'). "
                "Unset QT_QPA_PLATFORM or pass --platform cocoa.",
                file=sys.stderr,
            )
        elif _is_linux() and selected in _WINDOWS_ONLY_QT_PLATFORMS | _MACOS_ONLY_QT_PLATFORMS:
            print(
                f"warning: QT_QPA_PLATFORM={selected!r} is not a Linux Qt plugin "
                "and will not load on Linux (use 'xcb', 'wayland' or 'offscreen'). "
                "Unset QT_QPA_PLATFORM or pass --platform offscreen for headless use.",
                file=sys.stderr,
            )

    if not _is_linux():
        return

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
    """Fail early with an actionable message when no display is reachable.

    Only Linux needs ``DISPLAY`` / ``WAYLAND_DISPLAY``: the Qt
    ``windows`` plugin on Windows and the ``cocoa`` plugin on macOS
    talk to the native window server directly and need no such
    environment variables. Requiring them on Windows made the app
    refuse to start with "no display available" even though a display
    was present.
    """
    if os.environ.get("QT_QPA_PLATFORM") in _HEADLESS_QT_PLATFORMS:
        return
    if _is_windows() or _is_macos():
        # Native plugin; if the session is truly headless (e.g. a
        # Windows Server session 0 service) Qt reports its own error.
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
            "Qt platform plugin to use (e.g. windows, cocoa, xcb, wayland, "
            "offscreen). Overrides QT_QPA_PLATFORM. Default: Qt auto-detect "
            f"({_default_qt_platform_help()})."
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
