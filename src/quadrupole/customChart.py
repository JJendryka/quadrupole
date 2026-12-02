import logging
from typing import Any

from PySide6.QtCharts import (
    QChart,
    QChartView,
    QLineSeries,
    QLogValueAxis,
    QScatterSeries,
    QValueAxis,
    QXYSeries,
)
from PySide6.QtCore import QMargins, Qt, Signal, Slot
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QCheckBox, QWidget

from quadrupole.config import ParamConfig
from quadrupole.utils import FLOAT_VALIDATOR, DataPacket

# Canonical plot types and their accepted aliases (config + UI).
PLOT_TYPES = ("lines", "points", "both")
PLOT_TYPE_ALIASES = {
    "line": "lines",
    "lines": "lines",
    "point": "points",
    "points": "points",
    "scatter": "points",
    "both": "both",
    "line+points": "both",
    "lines+points": "both",
    "lines + points": "both",
    "line + points": "both",
}
# Display text for each canonical plot type (used in the combobox).
PLOT_TYPE_LABELS = {"lines": "Lines", "points": "Points", "both": "Lines + Points"}


def parse_plot_type(value: Any, default: str = "lines") -> str:
    """Normalise a plot-type value to ``"lines"``, ``"points"`` or ``"both"``.

    Accepts the canonical names plus aliases such as ``"line"``,
    ``"scatter"`` or ``"lines+points"`` (case-insensitive). Unknown
    values fall back to ``default`` (itself normalised) and are logged.
    """
    if isinstance(value, str):
        normalised = PLOT_TYPE_ALIASES.get(value.strip().lower())
        if normalised is not None:
            return normalised
    logging.warning(f"Invalid plot type {value!r}; falling back to {default!r}")
    fallback = PLOT_TYPE_ALIASES.get(str(default).strip().lower(), "lines")
    return fallback


class CustomChart(QWidget):
    # Default plot type for this chart; subclasses override to preserve
    # their historical behaviour (time chart: lines, 2D chart: points).
    defaultPlotType = "lines"
    # Marker size for the points (scatter) series.
    markerSize = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        self.chart = QChart()
        self.chartView = ModifiedChartView(self.chart)
        # Subclasses assign their own Ui_* type in setupUi(); Any avoids
        # a union of incompatible generated UI classes.
        self.ui: Any = None
        self.setupUi()

        self.plotType: str = parse_plot_type(self.defaultPlotType)
        # One line series and one scatter series per parameter, kept in
        # sync so the plot type can be switched live (including "both")
        # without losing data. ``self.series`` is kept as an alias of
        # ``lineSeries`` for backwards compatibility.
        self.lineSeries: dict[str, QLineSeries] = {}
        self.scatterSeries: dict[str, QScatterSeries] = {}
        self.series: dict[str, QLineSeries] = self.lineSeries

        self.xAxis: QValueAxis | QLogValueAxis = QValueAxis()
        self.yAxis: QValueAxis | QLogValueAxis = QValueAxis()

        self.xMin: float = 0
        self.xMax: float = 1
        self.yMin: float = -1
        self.yMax: float = 1

        self.timestamps: list[float] = []

        self.initialize()

        self.checkboxes: dict[str, QCheckBox] = {}

        self.data: dict[str, list[float]] = {}
        self.params: dict[str, ParamConfig] = {}

        self.is_x_log = False
        self.is_y_log = False

    def setupUi(self) -> None:
        raise NotImplementedError

    def updateSeries(self, packet: DataPacket) -> None:
        raise NotImplementedError

    def scale(self, force: bool = False) -> None:
        raise NotImplementedError

    def initialize(self):
        # Visual settings
        self.chart.setMargins(QMargins(0, 0, 0, 0))
        self.chart.layout().setContentsMargins(0, 0, 0, 0)
        self.chartView.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.chart.legend().setVisible(False)

        # Axis settings
        self.xAxis.setLabelFormat("%.2e")
        self.yAxis.setLabelFormat("%.2e")

        self.chart.addAxis(self.xAxis, Qt.AlignmentFlag.AlignBottom)
        self.chart.addAxis(self.yAxis, Qt.AlignmentFlag.AlignLeft)

        # Setting zooming by rect
        self.chartView.setRubberBand(QChartView.RectangleRubberBand)  # ty: ignore[missing-attribute]

        # Connecting signals
        self.chartView.mouseMoved.connect(self.mouseMoved)
        self.ui.resetButton.clicked.connect(self.resetView)
        self.chartView.viewChanged.connect(self.viewChanged)

    def setup(self, params: dict[str, ParamConfig]):
        self.params = params
        for identifier, param in params.items():
            # Creating a line and a scatter series for each parameter,
            # kept in sync so the plot type can be switched live.
            line = self.createLineSeries()
            scatter = self.createScatterSeries()
            self.lineSeries[identifier] = line
            self.scatterSeries[identifier] = scatter
            for series in (line, scatter):
                self.chart.addSeries(series)
                series.attachAxis(self.xAxis)
                series.setUseOpenGL(True)
                series.attachAxis(self.yAxis)
                series.setName(param.display_name)
                series.setVisible(False)
            # Same colour for both series of a parameter.
            scatter.setColor(line.color())

            # Creating checkboxes for parameters
            self.checkboxes[identifier] = QCheckBox(param.display_name)
            self.ui.checkboxLayout.addWidget(self.checkboxes[identifier])
            self.checkboxes[identifier].setStyleSheet("QCheckBox {background-color:" + line.color().name() + "}")
            # Bind identifier as a default arg so the lambda captures this iteration's value.
            self.checkboxes[identifier].clicked.connect(
                lambda value, identifier=identifier: self.checkboxClicked(identifier, value)
            )

            self.data[identifier] = []

        # Setting lineedits
        self.ui.minXEdit.setValidator(FLOAT_VALIDATOR)
        self.ui.maxXEdit.setValidator(FLOAT_VALIDATOR)
        self.ui.minYEdit.setValidator(FLOAT_VALIDATOR)
        self.ui.maxYEdit.setValidator(FLOAT_VALIDATOR)
        self.ui.minXEdit.editingFinished.connect(self.scaleChanged)
        self.ui.maxXEdit.editingFinished.connect(self.scaleChanged)
        self.ui.minYEdit.editingFinished.connect(self.scaleChanged)
        self.ui.maxYEdit.editingFinished.connect(self.scaleChanged)
        self.ui.logXAxisCheckbox.stateChanged.connect(self.setLogXAxis)
        self.ui.logYAxisCheckbox.stateChanged.connect(self.setLogYAxis)

        # Plot-type combobox (present in the time and 2D chart UIs).
        plot_type_combobox = getattr(self.ui, "plotTypeCombobox", None)
        if plot_type_combobox is not None:
            # Ensure each item carries its canonical plot type as data.
            for index in range(plot_type_combobox.count()):
                if plot_type_combobox.itemData(index) is None:
                    plot_type_combobox.setItemData(
                        index, parse_plot_type(plot_type_combobox.itemText(index), default=self.plotType)
                    )
            plot_type_combobox.currentIndexChanged.connect(self._plotTypeComboboxChanged)
            self._syncPlotTypeCombobox()

        logging.debug("Setup complete")

    def createLineSeries(self) -> QLineSeries:
        return QLineSeries()

    def createScatterSeries(self) -> QScatterSeries:
        series = QScatterSeries()
        series.setMarkerSize(self.markerSize)
        return series

    def createSeries(self) -> QXYSeries:
        """Backwards-compatible alias: the line series for a parameter."""
        return self.createLineSeries()

    def _allSeries(self) -> list[QXYSeries]:
        return [*self.lineSeries.values(), *self.scatterSeries.values()]

    def appendPoint(self, identifier: str, x: float, y: float) -> None:
        """Append a point to both series of a parameter (keeps them in sync)."""
        if identifier in self.lineSeries:
            self.lineSeries[identifier].append(x, y)
        if identifier in self.scatterSeries:
            self.scatterSeries[identifier].append(x, y)

    def getPlotType(self) -> str:
        return self.plotType

    def setPlotType(self, plot_type: Any) -> None:
        """Switch between ``"lines"``, ``"points"`` and ``"both"`` live."""
        self.plotType = parse_plot_type(plot_type, default=self.plotType)
        logging.debug(f"Setting plot type to {self.plotType}")
        self._syncPlotTypeCombobox()
        for identifier in self.params:
            self._updateSeriesVisibility(identifier)

    def _plotTypeComboboxChanged(self, _index: int) -> None:
        combobox = getattr(self.ui, "plotTypeCombobox", None)
        if combobox is None:
            return
        data = combobox.currentData()
        self.setPlotType(data if data is not None else combobox.currentText())

    def _syncPlotTypeCombobox(self) -> None:
        combobox = getattr(self.ui, "plotTypeCombobox", None)
        if combobox is None:
            return
        index = combobox.findData(self.plotType)
        if index == -1:
            index = combobox.findText(PLOT_TYPE_LABELS.get(self.plotType, ""))
        if index != -1 and combobox.currentIndex() != index:
            combobox.blockSignals(True)
            combobox.setCurrentIndex(index)
            combobox.blockSignals(False)

    def _updateSeriesVisibility(self, identifier: str) -> None:
        checkbox = self.checkboxes.get(identifier)
        checked = checkbox.isChecked() if checkbox is not None else False
        if identifier in self.lineSeries:
            self.lineSeries[identifier].setVisible(checked and self.plotType in ("lines", "both"))
        if identifier in self.scatterSeries:
            self.scatterSeries[identifier].setVisible(checked and self.plotType in ("points", "both"))

    def addData(self, packet: DataPacket):
        # Saving timestamps
        self.timestamps.append(packet.timestamp)

        # Adding data
        for identifier, value in packet.data.items():
            if self.is_y_log:
                self.data[identifier].append(abs(value))
            else:
                self.data[identifier].append(value)
        self.updateSeries(packet)

        self.scale()

    def checkboxClicked(self, param, value):
        self._updateSeriesVisibility(param)
        self.scale()

    def clear(self):
        for series in self._allSeries():
            series.clear()
        for k in self.data.keys():
            self.data[k] = []

        logging.debug("Clearing series and data")

    @Slot(float, float)
    def mouseMoved(self, x: float, y: float):
        self.ui.xLabel.setText(f"{x:.2E}")
        self.ui.yLabel.setText(f"{y:.2E}")

    def scaleChanged(self):
        self.xMin = float(self.ui.minXEdit.text())
        self.xMax = float(self.ui.maxXEdit.text())
        self.yMin = float(self.ui.minYEdit.text())
        self.yMax = float(self.ui.maxYEdit.text())

        self.updateXRange()
        self.updateYRange()

    def updateXRange(self):
        xMin = self.xMin
        xMax = self.xMax
        if self.is_x_log:
            xMin = max(self.xMin, 1e-20)
            xMax = max(self.xMax, 1e-18)
        self.xAxis.setRange(xMin, xMax)
        self.ui.minXEdit.setText(f"{xMin:.2E}")
        self.ui.maxXEdit.setText(f"{xMax:.2E}")

    def updateYRange(self):
        yMin = self.yMin
        yMax = self.yMax
        if self.is_y_log:
            yMin = max(self.yMin, 1e-20)
            yMax = max(self.yMax, 1e-18)
        self.yAxis.setRange(yMin, yMax)
        self.ui.minYEdit.setText(f"{yMin:.2E}")
        self.ui.maxYEdit.setText(f"{yMax:.2E}")

    def viewChanged(self):
        self.xMin = self.xAxis.min()
        self.xMax = self.xAxis.max()
        self.updateXRange()

        self.yMin = self.yAxis.min()
        self.yMax = self.yAxis.max()
        self.updateYRange()

    def resetView(self):
        self.scale(True)

    def setLogXAxis(self, is_log=True):
        self.is_x_log = is_log
        logging.debug(f"Setting x axis to {'log' if is_log else 'linear'}")

        for series in self._allSeries():
            series.detachAxis(self.xAxis)
        self.chart.removeAxis(self.xAxis)

        if is_log:
            self.xAxis = QLogValueAxis()
            self.xAxis.setBase(10)
        else:
            self.xAxis = QValueAxis()
        self.xAxis.setLabelFormat("%.2e")

        self.chart.addAxis(self.xAxis, Qt.AlignmentFlag.AlignBottom)
        for series in self._allSeries():
            series.attachAxis(self.xAxis)

        self.updateXRange()

    def setLogYAxis(self, is_log=True):
        self.is_y_log = is_log
        logging.debug(f"Setting y axis to {'log' if is_log else 'linear'}")

        for series in self._allSeries():
            series.detachAxis(self.yAxis)
        self.chart.removeAxis(self.yAxis)

        if is_log:
            self.yAxis = QLogValueAxis()
            self.yAxis.setBase(10)
        else:
            self.yAxis = QValueAxis()
        self.yAxis.setLabelFormat("%.2e")

        self.chart.addAxis(self.yAxis, Qt.AlignmentFlag.AlignLeft)
        for series in self._allSeries():
            series.attachAxis(self.yAxis)

        self.updateYRange()


class ModifiedChartView(QChartView):
    mouseMoved = Signal(float, float)
    viewChanged = Signal()

    def __init__(self, chart):
        super().__init__(chart)
        self.setMouseTracking(True)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        widgetPos = event.localPos()
        scenePos = self.mapToScene(widgetPos.x(), widgetPos.y())
        chartPos = self.chart().mapFromScene(scenePos)
        value = self.chart().mapToValue(chartPos)

        self.mouseMoved.emit(value.x(), value.y())

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self.viewChanged.emit()
