from typing import Any


class Controller:
    def __init__(self, config: Any) -> None:
        self.config = config

    @staticmethod
    def getName() -> str:
        raise NotImplementedError

    @staticmethod
    def getIsEditableDict() -> dict[str, bool]:
        raise NotImplementedError

    @staticmethod
    def getUnitDict() -> dict[str, str]:
        raise NotImplementedError

    @staticmethod
    def getMinDict() -> dict[str, float]:
        raise NotImplementedError

    @staticmethod
    def getMaxDict() -> dict[str, float]:
        raise NotImplementedError

    def connect(self) -> bool:
        raise NotImplementedError

    def adjust(self, param: str, value: float) -> None:
        raise NotImplementedError

    def read(self, param: str) -> float:
        raise NotImplementedError

    def enable(self, state: bool) -> None:
        raise NotImplementedError
