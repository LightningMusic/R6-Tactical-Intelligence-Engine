"""
Sensitivity tab: what the host plays on right now, Hector's SensBridge opened with those settings filled in, and how
they did on each sensitivity they have used (integration/sensitivity.py, analysis/sens_results.py).
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from analysis.sens_results import MIN_ROUNDS, UNTRACKED_MATCHES, SensRow, by_setup
from integration import sensitivity

COLUMNS = ["Sensitivity", "Matches", "Rounds", "Rating", "K-D", "Headshot kills", "Shots that hit"]


def describe_setup(setup: Optional[dict]) -> str:
    if setup is None:
        return f"Not tracked (last {UNTRACKED_MATCHES} matches)"
    s = setup["siege"]
    text = f"{s.get('MouseYawSensitivity', 0):g} / {s.get('MousePitchSensitivity', 0):g}"
    ads = sensitivity.ads_value(s)
    if ads:
        text += f", ADS {ads:g}"
    dpi = setup.get("dpi")
    cm = sensitivity.cm360(s.get("MouseYawSensitivity"), s.get("MouseSensitivityMultiplierUnit"), dpi)
    text += f", {dpi:g} DPI ({cm:.1f} cm per full turn)" if cm else ", mouse DPI not entered"
    return text + (", Windows acceleration on" if sensitivity.acceleration_risk(setup) else "")


def row_cells(r: SensRow) -> list[str]:
    pct = lambda v: "–" if v is None else f"{v:.0%}"
    return [describe_setup(r.setup), str(r.matches), str(r.rounds) + ("" if r.enough else " (too few)"),
            "–" if r.rating is None else f"{r.rating:.2f}", f"{r.kills}-{r.deaths}", pct(r.headshot_rate),
            pct(r.hit_rate)]


class _Loader(QObject):
    done = Signal(object)

    def __init__(self, player_id: int):
        super().__init__()
        self._player_id = player_id

    def run(self) -> None:
        try:
            from database.repositories import Repository
            self.done.emit(by_setup(Repository(), self._player_id))
        except Exception as e:                                          # noqa: BLE001 - shown in the tab
            self.done.emit(e)


class SensitivityView(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._setup: Optional[dict] = None
        self._thread: Optional[QThread] = None
        self._build()

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(30, 30, 30, 30)
        layout.setSpacing(20)

        title = QLabel("Sensitivity")
        title.setStyleSheet("font-size: 22px; font-weight: bold;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        now = QGroupBox("On this PC right now")
        box = QVBoxLayout(now)
        self.now_label = self._text(box, "font-size: 14px;")
        self.warning_label = self._text(box, "color: #e0a030;")
        row = QHBoxLayout()
        row.addWidget(QLabel("Mouse DPI:"))
        self.dpi_edit = QLineEdit()
        self.dpi_edit.setFixedWidth(90)
        self.dpi_edit.returnPressed.connect(self.save_dpi)
        row.addWidget(self.dpi_edit)
        self._button(row, "Save DPI", self.save_dpi)
        row.addSpacing(20)
        self._button(row, "Open SensBridge", lambda: self.open_tool(""))
        self._button(row, "Practice range", lambda: self.open_tool("protolab.html"))
        self._button(row, "↺ Read settings again", self.refresh)
        row.addStretch()
        box.addLayout(row)
        self.message = self._text(box, "color: #999;")
        layout.addWidget(now)

        results = QGroupBox("How you did on each sensitivity")
        box = QVBoxLayout(results)
        row = QHBoxLayout()
        self.player_box = QComboBox()
        row.addWidget(QLabel("Player:"))
        row.addWidget(self.player_box)
        self.load_button = self._button(row, "Show results", self.load_results)
        row.addStretch()
        box.addLayout(row)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setMinimumHeight(180)
        box.addWidget(self.table)
        self._text(box, "color: #999;").setText(
            "Matches are tagged with your settings when you import them on the PC you played on, within a day. "
            f"Under {MIN_ROUNDS} rounds is too few to compare. \"Shots that hit\" counts shots fired toward an enemy. "
            "Maps, opponents and guns also change these numbers, so a small difference means nothing.")
        layout.addWidget(results)
        layout.addStretch()

    @staticmethod
    def _text(layout, style: str) -> QLabel:
        label = QLabel("")
        label.setWordWrap(True)
        label.setStyleSheet(style)
        layout.addWidget(label)
        return label

    @staticmethod
    def _button(layout, text: str, slot) -> QPushButton:
        b = QPushButton(text)
        b.clicked.connect(lambda _checked=False: slot())
        layout.addWidget(b)
        return b

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        """Re-read Siege's settings file and the mouse settings."""
        self._fill_players()
        self.message.setText("" if sensitivity.tool() else "SensBridge isn't in this copy of the app.")
        self.warning_label.setText("")
        try:
            self._setup = sensitivity.current()
        except Exception as e:                                          # noqa: BLE001 - shown in the tab
            self._setup = None
            self.now_label.setText(f"Couldn't read Siege's settings: {e}")
            return
        if self._setup is None:
            self.now_label.setText("Siege has no saved settings on this PC yet.")
            return
        self._setup["dpi"] = dpi = sensitivity.get_dpi()
        if dpi and not self.dpi_edit.hasFocus():
            self.dpi_edit.setText(f"{dpi:g}")
        self.now_label.setText("Siege, horizontal / vertical: " + describe_setup(self._setup))
        if sensitivity.acceleration_risk(self._setup):
            self.warning_label.setText(
                "Windows \"Enhance pointer precision\" is on and Siege's raw mouse input is off. If that reaches the "
                "game, a fast flick turns you further than a slow one over the same distance. To test it: in the "
                "shooting range, slide the mouse the same distance once slowly and once fast. If you don't end up "
                "turned the same amount, acceleration is on, and the cm above only holds for slow movement.")

    def _fill_players(self) -> None:
        if self.player_box.count():
            return
        from database.repositories import Repository
        repo = Repository()
        for p in repo.get_team_players():
            self.player_box.addItem(p.name, p.player_id)
        recorded = [s.get("player") for s in sensitivity.stamps(repo.db).values()]
        if recorded:
            linked = {a.lower(): p["name"] for p in repo.get_team_players_with_aliases()
                      for a in [p["name"], *p["aliases"]]}
            self.player_box.setCurrentText(linked.get(str(recorded[-1]).lower(), ""))

    def save_dpi(self) -> bool:
        if self._setup is None or sensitivity.tool() is None:
            return False
        try:
            sensitivity.save_profile(self._setup, self.dpi_edit.text().strip())
        except ValueError as e:
            self.message.setText(f"DPI not saved: {e}")
            return False
        self.dpi_edit.clearFocus()
        self.refresh()
        self.message.setText("Saved.")
        return True

    def open_tool(self, page: str) -> None:
        if sensitivity.tool() is None:
            return
        # Siege's current settings go in first, so the tool always opens on what is really being played.
        has_profile = bool(self.dpi_edit.text().strip()) and self.save_dpi()
        try:
            sensitivity.open_tool(page)
        except Exception as e:                                          # noqa: BLE001 - shown in the tab
            self.message.setText(f"Couldn't open SensBridge: {e}")
            return
        self.message.setText("Opened in your browser." if has_profile else
                             "Opened in your browser without your settings, because it needs your mouse DPI. Don't know "
                             "it? The practice range's calibration measures it with a ruler, in Chrome or Edge.")

    def load_results(self) -> None:
        player = self.player_box.currentData()
        if player is None or self._thread is not None:
            return
        self.load_button.setEnabled(False)
        self.load_button.setText("Working…")
        self._thread = QThread()
        self._loader = _Loader(player)
        self._loader.moveToThread(self._thread)
        self._thread.started.connect(self._loader.run)
        self._loader.done.connect(self._show_results)
        self._thread.start()

    def _show_results(self, rows) -> None:
        self._thread.quit()
        self._thread.wait()
        self._thread = None
        self.load_button.setEnabled(True)
        self.load_button.setText("Show results")
        if isinstance(rows, Exception):
            self.message.setText(f"Couldn't work out the results: {rows}")
            return
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, text in enumerate(row_cells(r)):
                self.table.setItem(i, j, QTableWidgetItem(text))
