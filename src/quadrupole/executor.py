import csv
import datetime
import logging
import pathlib
import time
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from quadrupole.config import Config, ControllerConfig, ParamConfig, parse_repeat_count
from quadrupole.controllers import discover_controllers
from quadrupole.controllers.controller import Controller
from quadrupole.utils import DataPacket


class Executor(QObject):
    exited = Signal()
    measured = Signal(DataPacket)
    stoped = Signal()
    controllersConnected = Signal(object)

    def __init__(self, config, parent: QObject | None = None):
        super().__init__(parent)

        self.config: Config = config

        self.controllerTemplates: dict[str, type[Controller]] = {}
        self.controllers: dict[str, Controller] = {}
        self.params: dict[str, ParamConfig] = {}
        self.timer: QTimer | None = None
        self.delay = 0.1
        # Extra pause before each 1D sweep (see loop()).
        self.sweepDelay = 0.0
        self.counter = 0
        self.startTime = time.time()
        self.paramValues: dict[str, float | None] = {}

        self.file: Any = None
        self.title: str | None = None
        self.comment: str | None = None

        self.sweepOneEnabled: bool = False
        self.sweepOneParam: str | None = None
        self.sweepOneMin: float = 0
        self.sweepOneMax: float = 0
        self.sweepOneSteps: int = 2
        self.sweepOneLog: bool = False

        self.sweepTwoEnabled: bool = False
        self.sweepTwoParam: str | None = None
        self.sweepTwoMin: float = 0
        self.sweepTwoMax: float = 0
        self.sweepTwoSteps: int = 2
        self.sweepTwoLog: bool = False

        self.fileSweepEnabled: bool = False
        self.fileSweepName: str = ""

        self.fileSweepData: dict[str, list[float]] = {}
        self.fileSweepSteps: int = 0

        # How many times the same sweep/profile configuration is
        # repeated: ``int >= 1`` for a finite count, ``None`` for
        # infinite repetition (until stopped manually). Defaults to
        # the config value (``defaults.repeat``), normally ``1``.
        # The GUI overrides it via :meth:`repeatSet` on every start.
        self.repeatCount: int | None = getattr(config, "repeat_count", 1)

        self.sweepTwoValue = 0

        # Current values of the virtual parameters declared in the
        # config (``virtual_params``), keyed by their configured name.
        # Replaces the former fixed ``self.a`` .. ``self.d`` attributes.
        self.virtualValues: dict[str, float] = {}
        # Virtual param names already reported as colliding with a
        # controller param, so re-calling _addVirtualParams() (e.g.
        # from addController) does not log the same error repeatedly.
        self._omittedVirtualParams: set[str] = set()
        self.depending: list[str] = []

        for controller in self.config.controllers:
            for param in controller.params:
                assert param.name is not None
                if param.name in self.params:
                    logging.error(f"Omitting duplicate parameter {param.name!r}")
                    continue
                self.params[param.name] = param
                self.paramValues[param.name] = None

        self._addVirtualParams()
        self._addDelayParam()

    # -- virtual parameters -------------------------------------------------

    def _addVirtualParams(self) -> None:
        """Register every virtual parameter from the config in ``self.params``.

        Idempotent: re-calling this (e.g. the safeguard call in
        :meth:`addController`, once per connected controller) silently
        skips virtual parameters that are already registered, mirroring
        :meth:`_addDelayParam`. Only a genuine collision with a
        non-virtual (controller) parameter is logged, and only once.
        """
        # Tolerate instances created without __init__ having run the
        # full setup (e.g. unpickling); normally set in __init__.
        omitted = getattr(self, "_omittedVirtualParams", None)
        if omitted is None:
            omitted = self._omittedVirtualParams = set()
        for virtual in getattr(self.config, "virtual_params", []) or []:
            if virtual.name in self.virtualValues:
                continue
            if virtual.name in self.params:
                if virtual.name not in omitted:
                    omitted.add(virtual.name)
                    logging.error(f"Omitting virtual param {virtual.name!r}: name already in use")
                continue
            param = virtual.to_param_config()
            assert param.name is not None
            self.params[param.name] = param
            self.virtualValues[param.name] = float(param.default or 0)

    def _addDelayParam(self) -> None:
        """Register the built-in editable Delay parameters (once).

        ``Delay`` is the per-step pause applied before every
        measurement. ``Sweep Delay`` is an additional pause applied
        before each 1D sweep (see :meth:`loop`); it defaults to ``0``
        so existing configs are unaffected unless it is set.
        """
        if "Delay" not in self.params:
            delay = ParamConfig()
            delay.name = "Delay"
            delay.unit = "s"
            delay.editable = True
            delay.default = self.config.defaults.get("delay", 0.1)
            delay.min = 0
            self.params["Delay"] = delay

        if "Sweep Delay" not in self.params:
            sweep_delay = ParamConfig()
            sweep_delay.name = "Sweep Delay"
            sweep_delay.unit = "s"
            sweep_delay.editable = True
            sweep_delay.default = self.config.defaults.get("sweepDelay", self.config.defaults.get("sweep_delay", 0))
            sweep_delay.min = 0
            self.params["Sweep Delay"] = sweep_delay

    def _evalContext(self, x: float) -> dict[str, float]:
        """Variables available to ``eval_set`` / ``eval_get`` expressions."""
        return {"x": x, **self.virtualValues}

    def _evalExpression(self, expression: str, x: float) -> float:
        """Evaluate an ``eval_set`` / ``eval_get`` expression safely.

        Only a small set of builtins is available; on any error the
        original value ``x`` is returned and the error is logged
        instead of crashing the measurement loop.
        """
        safe_builtins = {"abs": abs, "min": min, "max": max, "round": round}
        try:
            return float(eval(expression, {"__builtins__": safe_builtins}, self._evalContext(x)))
        except Exception:
            logging.exception(f"Failed to evaluate expression {expression!r}")
            return x

    # Backwards-compatible aliases for the former fixed a/b/c/d attributes.
    # They only exist if a virtual parameter with that name is configured.
    @property
    def a(self) -> float:
        return self.virtualValues.get("a", 0)

    @a.setter
    def a(self, value: float) -> None:
        self.virtualValues["a"] = value

    @property
    def b(self) -> float:
        return self.virtualValues.get("b", 0)

    @b.setter
    def b(self, value: float) -> None:
        self.virtualValues["b"] = value

    @property
    def c(self) -> float:
        return self.virtualValues.get("c", 0)

    @c.setter
    def c(self, value: float) -> None:
        self.virtualValues["c"] = value

    @property
    def d(self) -> float:
        return self.virtualValues.get("d", 0)

    @d.setter
    def d(self, value: float) -> None:
        self.virtualValues["d"] = value

    def initControllers(self) -> None:
        self.controllerTemplates = discover_controllers()

        for controller in self.config.controllers:
            if controller.type is None:
                logging.error("Omitting controller without a type")
                continue
            template = self.controllerTemplates.get(controller.type)
            if template is None:
                logging.error(f'Unknown controller type "{controller.type}"; omitting it')
                continue
            try:
                instance = template(controller)
            except Exception:
                logging.exception(f'Failed to create "{controller.type}" controller; omitting it')
                continue
            # Controllers parse their config in __init__ via parseConfig();
            # a False result means parsing failed, so omit the controller.
            # (parseConfig is idempotent for all current controllers.)
            parse_config = getattr(instance, "parseConfig", None)
            if callable(parse_config):
                try:
                    if parse_config() is False:
                        logging.error(f'"{controller.type}" controller failed to parse its config; omitting it')
                        continue
                except Exception:
                    logging.exception(f'"{controller.type}" controller failed to parse its config; omitting it')
                    continue
            self.addController(instance, controller)

    def addController(self, controller: Controller, config: ControllerConfig) -> None:
        if controller.connect():
            isEditableDict = controller.getIsEditableDict()
            unitDict = controller.getUnitDict()
            minDict = controller.getMinDict()
            maxDict = controller.getMaxDict()

            # For each param in config for this controller
            for param in config.params:
                assert param.name is not None
                assert param.type is not None
                if param.name not in self.params:
                    logging.error(f"Omitting unknown parameter {param.name!r} for {config.type}")
                    continue
                # Assosiate name of param with controller
                if param.name in self.controllers:
                    logging.error(f"Duplicate parameter {param.name!r}; keeping first controller")
                    continue
                self.controllers[param.name] = controller

                # Set whether editable in its paramConfig
                if self.params[param.name].editable is None:
                    if param.type in isEditableDict:
                        self.params[param.name].editable = isEditableDict[param.type]
                    else:
                        logging.warning(f"No param type: {param.type} in isEditableDict for {config.type}")
                        self.params[param.name].editable = False

                # Set appropriate unit in its paramConfig
                if self.params[param.name].unit is None:
                    if param.type in unitDict:
                        self.params[param.name].unit = unitDict[param.type]
                    else:
                        logging.warning(f"No param type: {param.type} in unitDict for {config.type}")
                        self.params[param.name].unit = "-"

                # Set minimal value in its paramConfig
                if self.params[param.name].editable:
                    if self.params[param.name].min is None:
                        if param.type in minDict:
                            self.params[param.name].min = minDict[param.type]
                        else:
                            logging.warning(f"No param type: {param.type} in minDict for {config.type}")
                            self.params[param.name].min = -1e99

                # Set maximal value in its paramConfig
                if self.params[param.name].editable:
                    if self.params[param.name].max is None:
                        if param.type in maxDict:
                            self.params[param.name].max = maxDict[param.type]
                        else:
                            logging.warning(f"No param type: {param.type} in maxDict for {config.type}")
                            self.params[param.name].max = 1e99

                if param.depending and param.name not in self.depending:
                    self.depending.append(param.name)

        else:
            logging.error(f'"{config.type}" controller did not connect')

        # Delay and virtual parameters are registered once in __init__;
        # these are no-op safeguards in case addController is called
        # before/without that registration.
        self._addDelayParam()
        self._addVirtualParams()

    @Slot()
    def connectControllers(self):
        self.initControllers()

        for param in self.params.values():
            if param.editable:
                assert param.name is not None
                assert param.default is not None
                self.adjust(param.name, param.default)

        self.timer = QTimer()
        self.timer.timeout.connect(self.loop)
        self.timer.setInterval(10)

        self.controllersConnected.emit(self.params)

    def _cycleLength(self) -> int:
        """Number of steps in one sweep/profile cycle, or 0 if none.

        Mirrors the stopping priority in :meth:`loop`: a 1D/2D sweep
        takes precedence over a file sweep (the GUI makes them
        mutually exclusive). ``0`` means continuous measurement with
        no natural cycle, in which case repetition does not apply.
        """
        if self.sweepOneEnabled and self.sweepOneSteps > 0:
            if self.sweepTwoEnabled and self.sweepTwoSteps > 0:
                return self.sweepOneSteps * self.sweepTwoSteps
            return self.sweepOneSteps
        if self.fileSweepEnabled and self.fileSweepSteps > 0:
            return self.fileSweepSteps
        return 0

    def _stepInCycle(self) -> int:
        """Index of the current step within the current cycle."""
        cycle_length = self._cycleLength()
        return self.counter % cycle_length if cycle_length > 0 else self.counter

    def _cycleIndex(self) -> int:
        """Index (0-based) of the current repetition cycle."""
        cycle_length = self._cycleLength()
        return self.counter // cycle_length if cycle_length > 0 else 0

    def loop(self):
        assert self.timer is not None
        self.timer.stop()

        self.setParameters()

        if self.file is None:
            self.openFile()

        # Extra pause before each 1D sweep: at the start of the
        # measurement (counter == 0) and between the inner sweeps
        # of a 2D sweep (counter is a multiple of sweepOneSteps).
        # Applied after setParameters() so the first value of the
        # sweep has time to settle before it is measured.
        if (
            self.sweepOneEnabled
            and self.sweepOneSteps > 0
            and self.counter % self.sweepOneSteps == 0
            and self.sweepDelay > 0
        ):
            logging.debug(f"Sweep Delay: sleeping {self.sweepDelay}s before 1D sweep at step {self.counter}")
            time.sleep(self.sweepDelay)

        time.sleep(self.delay)
        packet = DataPacket(time.time() - self.startTime, self.counter)
        for param in self.params.keys():
            packet.addData(param, self.read(param))

        line = ""
        for _param, value in packet.data.items():
            line += str(value) + "\t"
        line += datetime.datetime.now().strftime("%d-%m-%y %H:%M:%S.%f")
        line += "\n"
        assert self.file is not None
        self.file.write(line)

        self.measured.emit(packet)
        self.counter += 1

        cycle_length = self._cycleLength()

        # Close the current file at each inner-sweep boundary of a
        # 2D sweep (one file per inner sweep), and at each cycle
        # boundary otherwise (one file per repetition).
        if self.sweepTwoEnabled and self.sweepOneEnabled and self.sweepOneSteps > 0:
            if self.counter % self.sweepOneSteps == 0 and self.file is not None:
                self.file.close()
                self.file = None
        elif cycle_length > 0 and self.counter % cycle_length == 0 and self.file is not None:
            self.file.close()
            self.file = None

        # Handle stopping: stop after ``repeatCount`` full cycles
        # (never, when repeating infinitely). With no sweep/profile
        # there is no cycle, so measurement runs until stopped
        # manually, as before.
        if cycle_length > 0 and self.repeatCount is not None and self.counter >= cycle_length * self.repeatCount:
            self.stop()
        else:
            if cycle_length > 0 and self.counter % cycle_length == 0:
                logging.info(
                    f"Repeat cycle {self._cycleIndex() + 1}"
                    + (f" of {self.repeatCount}" if self.repeatCount is not None else " (infinite)")
                )
            self.timer.start()

    def read(self, param: str) -> float:
        if param == "Delay":
            return self.delay
        if param == "Sweep Delay":
            return self.sweepDelay
        if param in self.virtualValues:
            return self.virtualValues[param]
        if param not in self.controllers or param not in self.params:
            logging.error(f"Cannot read unknown parameter {param!r}")
            return 0.0
        value = self.controllers[param].read(param)
        eval_get = self.params[param].eval_get
        if eval_get is not None:
            value = self._evalExpression(eval_get, value)
        return value

    def setParameters(self) -> None:
        # Indices are computed within the current cycle so that the
        # same sweep/profile values are replayed on every repetition.
        step = self._stepInCycle()
        sweepOneIndex = step % self.sweepOneSteps if self.sweepOneSteps > 0 else 0
        sweepTwoIndex = step // self.sweepOneSteps if self.sweepOneSteps > 0 else 0

        if self.sweepOneEnabled:
            if self.sweepOneSteps <= 1:
                value = self.sweepOneMin
            elif self.sweepOneLog:
                value = self.sweepOneMin * (self.sweepOneMax / self.sweepOneMin) ** (
                    sweepOneIndex / (self.sweepOneSteps - 1)
                )
            else:
                value = (sweepOneIndex / (self.sweepOneSteps - 1)) * (
                    self.sweepOneMax - self.sweepOneMin
                ) + self.sweepOneMin
            assert self.sweepOneParam is not None
            self.adjust(self.sweepOneParam, value)

        if self.sweepTwoEnabled:
            if self.sweepTwoSteps <= 1:
                value = self.sweepTwoMin
            elif self.sweepTwoLog:
                value = self.sweepTwoMin * (self.sweepTwoMax / self.sweepTwoMin) ** (
                    sweepTwoIndex / (self.sweepTwoSteps - 1)
                )
            else:
                value = (sweepTwoIndex / (self.sweepTwoSteps - 1)) * (
                    self.sweepTwoMax - self.sweepTwoMin
                ) + self.sweepTwoMin
            self.sweepTwoValue = value
            assert self.sweepTwoParam is not None
            self.adjust(self.sweepTwoParam, value)

        if self.fileSweepEnabled:
            for param, values in self.fileSweepData.items():
                if 0 <= step < len(values):
                    self.adjust(param, values[step])

        for param in self.depending:
            param_value = self.paramValues[param]
            assert param_value is not None
            self.adjust(param, param_value)

    @Slot(str, float)
    def adjust(self, param: str, value: float) -> None:
        if param == "Delay":
            self.delay = max(0.0, value)
            return
        if param == "Sweep Delay":
            self.sweepDelay = max(0.0, value)
            return
        if param in self.virtualValues:
            # Clamp virtual parameters to their configured limits, if any.
            cfg = self.params.get(param)
            if cfg is not None:
                if cfg.min is not None and value < cfg.min:
                    value = cfg.min
                    logging.warning(f"Minimal value for {param} exceeded")
                if cfg.max is not None and value > cfg.max:
                    value = cfg.max
                    logging.warning(f"Maximal value for {param} exceeded")
            self.virtualValues[param] = value
            return
        if param not in self.controllers or param not in self.params:
            logging.error(f"Cannot adjust unknown parameter {param!r}")
            return

        self.paramValues[param] = value

        # Evaluate custom expression
        eval_set = self.params[param].eval_set
        if eval_set is not None:
            value = self._evalExpression(eval_set, value)

        # Check safety margins
        param_min = self.params[param].min
        if param_min is not None and value < param_min:
            value = param_min
            logging.warning(f"Minimal value for {param} exceeded")
        param_max = self.params[param].max
        if param_max is not None and value > param_max:
            value = param_max
            logging.warning(f"Maximal value for {param} exceeded")

        self.controllers[param].adjust(param, value)

    @Slot(str, str)
    def start(self, title, comment) -> None:
        assert self.timer is not None
        self.timer.start()
        self.startTime = time.time()

        self.title = title
        self.comment = comment

    @Slot()
    def pause(self) -> None:
        assert self.timer is not None
        self.timer.stop()

    @Slot()
    def stop(self) -> None:
        assert self.timer is not None
        self.timer.stop()
        if self.file is not None:
            self.file.close()
            self.file = None

        self.counter = 0
        self.stoped.emit()

    @Slot()
    def restart(self) -> None:
        assert self.timer is not None
        self.timer.start()

    @Slot()
    def exit(self):
        assert self.timer is not None
        self.timer.stop()
        if self.file is not None:
            self.file.close()
            self.file = None
        self.exited.emit()

    @Slot(bool, str, float, float, int, bool)
    def sweepOneSet(
        self,
        enabled: bool,
        param: str | None = None,
        minimum: float = 0,
        maximum: float = 0,
        steps: int = 2,
        log: bool = False,
    ):
        self.sweepOneEnabled = enabled
        self.sweepOneParam = param
        self.sweepOneMin = minimum
        self.sweepOneMax = maximum
        self.sweepOneSteps = steps
        self.sweepOneLog = log

    @Slot(bool, str, float, float, int, bool)
    def sweepTwoSet(
        self,
        enabled: bool,
        param: str | None = None,
        minimum: float = 0,
        maximum: float = 0,
        steps: int = 2,
        log: bool = False,
    ):
        self.sweepTwoEnabled = enabled
        self.sweepTwoParam = param
        self.sweepTwoMin = minimum
        self.sweepTwoMax = maximum
        self.sweepTwoSteps = steps
        self.sweepTwoLog = log

    @Slot(object)
    def repeatSet(self, count: object = 1) -> None:
        """Set how many times the sweep/profile is repeated.

        ``count`` is normalised with :func:`parse_repeat_count`, so
        ``None`` (and ``0``, ``"infinity"``, …) means infinite
        repetition and any ``int >= 1`` a finite number of cycles.
        """
        self.repeatCount = parse_repeat_count(count)
        logging.info("Repeat set to " + ("infinite" if self.repeatCount is None else f"{self.repeatCount} time(s)"))

    @Slot(bool, str)
    def fileSweepSet(self, enabled: bool, filename: str):
        self.fileSweepEnabled = enabled
        self.fileSweepName = filename
        self.fileSweepData = {}
        self.fileSweepSteps = 0

        if enabled:
            try:
                with open(filename, encoding="utf-8-sig") as f:
                    reader = csv.reader(f, skipinitialspace=True, dialect="excel")
                    header = next(reader, None)
                    if header is None:
                        logging.error(f"File sweep file is empty: {filename}")
                        self.fileSweepEnabled = False
                        return

                    # Read in header as list of parameter ID's
                    list_of_params = []
                    for name in header:
                        param = next((param for param in self.params.values() if param.name == name), None)
                        if param is not None and param.name is not None:
                            list_of_params.append(param.name)
                        else:
                            logging.error(f'No param named "{name}" found')

                    if not list_of_params:
                        logging.error(f"No valid parameters in file sweep file: {filename}")
                        self.fileSweepEnabled = False
                        return

                    # Create empty list for each parameter
                    for param in list_of_params:
                        self.fileSweepData[param] = []

                    # Fill in values for parameters and count rows
                    for row in reader:
                        if len(row) < len(list_of_params):
                            logging.error(f"Skipping short row in file sweep file: {row!r}")
                            continue
                        try:
                            values = [float(value) for value in row[: len(list_of_params)]]
                        except ValueError:
                            logging.error(f"Skipping non-numeric row in file sweep file: {row!r}")
                            continue
                        self.fileSweepSteps += 1
                        for index, value in enumerate(values):
                            self.fileSweepData[list_of_params[index]].append(value)
            except OSError:
                logging.exception(f"Couldn't load file sweep file: {filename}")
                self.fileSweepEnabled = False

    def openFile(self):
        data_dir = pathlib.Path("data")
        data_dir.mkdir(parents=True, exist_ok=True)
        t = datetime.datetime.now().strftime("%m-%d")
        val = ""
        if self.sweepTwoEnabled:
            val = (f"{self.sweepTwoValue:.2E}").replace(".", "dot")

        # Sanitise the user-supplied title so it cannot escape data/
        # or create subdirectories via path separators.
        safe_title = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (self.title or ""))

        # File index distinguishes inner sweeps (2D) and repetitions:
        # for a 1D/2D sweep it is the inner-sweep index, otherwise
        # (file sweep / continuous) the cycle index.
        if self.sweepOneEnabled and self.sweepOneSteps > 0:
            file_index = self.counter // self.sweepOneSteps
        else:
            file_index = self._cycleIndex()

        count = 0
        name = data_dir / f"{t}-{count}-{safe_title}-{file_index}-{val}.csv"
        while name.is_file():
            count += 1
            name = data_dir / f"{t}-{count}-{safe_title}-{file_index}-{val}.csv"

        # Explicit UTF-8 + newline="" so Windows does not translate
        # "\n" to "\r\n" (which would corrupt the CSV on re-read) and
        # non-ASCII units such as "°C" are not mangled by cp1252.
        self.file = open(name, "w+", encoding="utf-8", newline="")

        self.file.write(f"# {self.comment or ''}\n")

        header = ""
        for param in self.params.values():
            header += (param.name or "") + "\t"

        self.file.write(header)
        self.file.write("\n")

    @Slot(bool)
    def enable(self, bool):
        controllerSet = set(self.controllers.values())
        for controller in controllerSet:
            controller.enable(bool)
