import time
from enum import Enum

from PySide6.QtGui import QRegularExpressionValidator

FLOAT_VALIDATOR = QRegularExpressionValidator("[+-]?[0-9]*[.,]?[0-9]*([Ee][+-]?[0-9]+)?")


class State(Enum):
    STOPPED = 0
    RUNNING = 1
    PAUSED = 2


class DataPacket:
    def __init__(self, timestamp: float = time.time(), step=0):
        self.timestamp = timestamp
        self.step = step
        self.data = {}

    def addData(self, param: str, value: float) -> None:
        self.data[param] = value
