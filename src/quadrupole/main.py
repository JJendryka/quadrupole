"""Application entry point for the quadrupole measurement software."""

from __future__ import annotations

import argparse
import logging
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


def load_config(filename: pathlib.Path) -> Config:
    return Config(filename)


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
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_arguments(argv)
    setup_logging(args.level)
    config = load_config(args.config)
    app = QApplication(sys.argv)
    window = Main(config)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
