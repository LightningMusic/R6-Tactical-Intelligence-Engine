"""
Analysis > Aim & Settings: what to change on this PC so every PC aims the same, how the PCs differ, and how the host
did on each sensitivity. Everything is read automatically (integration/pc_setup.py, integration/aim.py); the advice
is analysis/aim_advice.py. Nothing is written to the PC until "Set this PC up" is pressed.
"""
from __future__ import annotations

import ctypes
from typing import Callable, Optional

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFrame, QGroupBox, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from analysis import aim_advice
from analysis.sens_results import MIN_ROUNDS, SensRow, by_setup, match_sensitivity, names_of
from integration import pc_setup, sensitivity

PLAN = ["Setting", "Now", "Change to", "Why"]
RESULTS = ["Sensitivity", "When", "Matches", "Rounds", "Rating", "K-D", "Headshot kills", "Shots that hit"]


def row_cells(r: SensRow) -> list[str]:
    pct = lambda v: "–" if v is None else f"{v:.0%}"
    if r.sens is None:
        name = "Not known"
    else:
        name = f"{r.sens}" + (f" on {r.setup['pc']}" if r.setup else "")
        cm = aim_advice.cm_of(r.setup) if r.setup else None
        name += f", {cm:.0f} cm per full turn" if cm else ""
    when = r.first if r.first == r.last else f"{r.first} to {r.last}"
    return [name, when, str(r.matches), str(r.rounds) + ("" if r.enough else " (too few)"),
            "–" if r.rating is None else f"{r.rating:.2f}", f"{r.kills}-{r.deaths}", pct(r.headshot_rate),
            pct(r.hit_rate)]


class _Job(QObject):
    done = Signal(str, object)

    def __init__(self, name: str, work: Callable):
        super().__init__()
        self._name, self._work = name, work

    def run(self) -> None:
        try:
            result = self._work()
        except Exception as e:                                          # noqa: BLE001 - shown in the tab
            result = e
        self.done.emit(self._name, result)


class PaperDialog(QDialog):
    """Measures the mouse's DPI: hold the left button, slide along the long side of a sheet of paper, let go."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Measure mouse DPI")
        self.setMinimumSize(520, 260)
        self.dpi: Optional[int] = None
        self._counts, self._down = 0, False
        layout = QVBoxLayout(self)
        how = QLabel("1. Put a sheet of printer paper (11 inches long) next to your mouse, long side left to right.\n"
                     "2. Line the mouse up with the left edge and hold the left button down inside this window.\n"
                     "3. Slide to the right edge in one straight line, then let go.\n\n"
                     "Do it two or three times: the number should barely change.")
        how.setWordWrap(True)
        layout.addWidget(how)
        self.result = QLabel("Waiting for the first slide…")
        self.result.setStyleSheet("font-size: 18px; font-weight: bold;")
        layout.addWidget(self.result)
        layout.addStretch()
        self.use = QPushButton("Use this DPI")
        self.use.setEnabled(False)
        self.use.clicked.connect(self.accept)
        layout.addWidget(self.use)

    def showEvent(self, event) -> None:
        super().showEvent(event)

        class Device(ctypes.Structure):
            _fields_ = [("page", ctypes.c_ushort), ("usage", ctypes.c_ushort), ("flags", ctypes.c_ulong),
                        ("window", ctypes.c_void_p)]

        device = Device(1, 2, 0, int(self.winId()))
        if not ctypes.windll.user32.RegisterRawInputDevices(ctypes.byref(device), 1, ctypes.sizeof(device)):
            self.result.setText("Windows wouldn't give this window the mouse's raw movement.")

    def nativeEvent(self, kind, message):
        from ctypes import wintypes
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == 0x00FF:                                       # WM_INPUT
            data, size = (ctypes.c_ubyte * 64)(), ctypes.c_uint(64)
            got = ctypes.windll.user32.GetRawInputData(ctypes.c_void_p(msg.lParam), 0x10000003, data,
                                                       ctypes.byref(size), 24)
            if got not in (0, 0xFFFFFFFF, -1):
                self.moved(data)
        return False, 0

    def moved(self, data) -> None:
        """One raw mouse report: a 24-byte header, then flags, buttons and the movement."""
        buttons = ctypes.c_ushort.from_buffer(data, 28).value
        if buttons & 1:
            self._counts, self._down = 0, True
        if self._down and not ctypes.c_ushort.from_buffer(data, 24).value & 1:      # relative movement only
            self._counts += ctypes.c_long.from_buffer(data, 36).value
        if buttons & 2 and self._down:
            self._down = False
            if abs(self._counts) < 1000:
                self.result.setText("That was too short. Slide along the whole sheet.")
                return
            self.dpi = pc_setup.measured_dpi(self._counts)
            self.result.setText(f"{self.dpi} DPI")
            self.use.setEnabled(True)


class SensitivityView(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._pc: Optional[dict] = None
        self._feel: Optional[dict] = None
        self._jobs: dict[str, tuple] = {}
        self._match_id: Optional[int] = None
        self._loaded = False
        self._build()

    # ── Layout ────────────────────────────────────────────

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)
        scroll = QScrollArea()                                          # or the tab would stretch every other tab
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        page = QWidget()
        scroll.setWidget(page)
        layout = QVBoxLayout(page)
        layout.setSpacing(14)
        self.match_label = self._text(layout, "font-size: 14px;")

        box = self._box(layout, "What to change on this PC")
        self.now_label = self._text(box, "font-size: 14px;")
        row = QHBoxLayout()
        row.addWidget(QLabel("Aim for:"))
        self.feel_box = QComboBox()
        self.feel_box.setMinimumWidth(330)
        self.feel_box.activated.connect(self._feel_chosen)
        row.addWidget(self.feel_box)
        row.addStretch()
        box.addLayout(row)
        self.why_label = self._text(box, "color: #999;")
        self.plan_table = self._table(box, PLAN, stretch=3)
        row = QHBoxLayout()
        self.apply_button = self._button(row, "✔ Set this PC up", self.apply)
        self.undo_button = self._button(row, "↺ Undo", self.undo)
        row.addSpacing(20)
        row.addWidget(QLabel("Mouse DPI:"))
        self.dpi_edit = QLineEdit()
        self.dpi_edit.setFixedWidth(80)
        self.dpi_edit.returnPressed.connect(self.save_dpi)
        row.addWidget(self.dpi_edit)
        self._button(row, "Save", self.save_dpi)
        self._button(row, "Measure with paper", self.measure)
        row.addStretch()
        box.addLayout(row)
        self.message = self._text(box, "color: #e0a030;")

        box = self._box(layout, "How your PCs differ")
        row = QHBoxLayout()
        row.addWidget(QLabel("Compare this PC with:"))
        self.other_box = QComboBox()
        self.other_box.setMinimumWidth(220)
        self.other_box.currentIndexChanged.connect(lambda _i: self._show_differences())
        row.addWidget(self.other_box)
        row.addStretch()
        box.addLayout(row)
        self.differ_label = self._text(box, "color: #999;")
        self.differ_table = self._table(box, ["Setting", "This PC", "Other PC"], stretch=0)

        box = self._box(layout, "How you did on each sensitivity")
        row = QHBoxLayout()
        row.addWidget(QLabel("Player:"))
        self.player_box = QComboBox()
        self.player_box.activated.connect(lambda _i: (self.load_results(), self._show_match()))
        row.addWidget(self.player_box)
        self.results_label = QLabel("")
        row.addWidget(self.results_label)
        row.addStretch()
        self._button(row, "Open SensBridge", lambda: self.open_tool(""))
        self._button(row, "Practice range", lambda: self.open_tool("protolab.html"))
        box.addLayout(row)
        self.results_table = self._table(box, RESULTS, stretch=0)
        self._text(box, "color: #999;").setText(
            "The sensitivity is read from each replay. It can't show the mouse's DPI, so the same number on two PCs can "
            f"still feel different. Under {MIN_ROUNDS} rounds is too few to compare. Maps, opponents and guns change "
            "these numbers too, so a small difference means nothing.")
        layout.addStretch()

    @staticmethod
    def _box(layout, title: str) -> QVBoxLayout:
        group = QGroupBox(title)
        layout.addWidget(group)
        return QVBoxLayout(group)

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

    @staticmethod
    def _table(layout, columns: list[str], stretch: int) -> QTableWidget:
        t = QTableWidget(0, len(columns))
        t.setHorizontalHeaderLabels(columns)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(t)
        return t

    @staticmethod
    def _fill(table: QTableWidget, rows: list[list[str]]) -> None:
        table.setRowCount(len(rows))
        for i, cells in enumerate(rows):
            for j, text in enumerate(cells):
                table.setItem(i, j, QTableWidgetItem(text))
        table.setVisible(bool(rows))
        height = table.horizontalHeader().sizeHint().height() + 4 + sum(table.rowHeight(i) for i in range(len(rows)))
        table.setFixedHeight(height)                                    # the page scrolls, not each table

    # ── Background work ───────────────────────────────────

    def _start(self, name: str, work: Callable, done: Callable) -> None:
        if name in self._jobs:
            return
        thread, job = QThread(), _Job(name, work)
        job.moveToThread(thread)
        thread.started.connect(job.run)
        job.done.connect(self._finish)                                  # a method, so it runs in the window's thread
        self._jobs[name] = (thread, job, done)
        thread.start()

    def _finish(self, name: str, result) -> None:
        thread, _job, done = self._jobs.pop(name)
        thread.quit()
        thread.wait()
        done(result)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._fill_players()
        self.refresh()
        self._show_match()
        if not self._loaded:
            self.load_results()

    # ── This PC ───────────────────────────────────────────

    def refresh(self) -> None:
        """Read this PC again and redo the advice."""
        self.now_label.setText(self.now_label.text() or "Reading this PC…")
        self._start("pc", pc_setup.snapshot, self._show_pc)

    def _show_pc(self, pc) -> None:
        if isinstance(pc, Exception) or pc is None:
            self._pc = None
            self.now_label.setText(f"Couldn't read this PC: {pc}" if pc else
                                   "Siege has no saved settings on this PC yet. Open Siege once, then come back.")
            self.apply_button.setEnabled(False)
            self._fill(self.plan_table, [])
            return
        self._pc = pc
        data = pc_setup.load()
        s, cm = pc["siege"], aim_advice.cm_of(pc)
        mouse = ", ".join(m["name"] for m in pc["mice"]) or "mouse not recognised"
        self.now_label.setText(
            f"{pc['pc']}: {mouse}, {'DPI not known' if not pc.get('dpi') else format(pc['dpi'], 'g') + ' DPI'}, "
            f"sensitivity {s.get('MouseYawSensitivity', 0):g} / {s.get('MousePitchSensitivity', 0):g}"
            + (f", {cm:.1f} cm of mouse travel for a full turn" if cm else ""))
        if not self.dpi_edit.hasFocus():
            self.dpi_edit.setText(f"{pc['dpi']:g}" if pc.get("dpi") else "")
        self.message.setText(
            "This isn't the mouse that was plugged in last time, so its DPI needs to be entered or measured."
            if pc.get("mouse_changed") else
            "" if pc.get("dpi") else
            "The mouse's DPI is needed to match this PC to the others. Razer mice are asked for it automatically while "
            "they are awake and Siege is closed. For any other mouse, measure it with a sheet of paper.")
        self._fill_feels(data)
        self._show_plan()
        self.undo_button.setEnabled(pc_setup.can_undo())
        chosen = self.other_box.currentData()
        self.other_box.blockSignals(True)
        self.other_box.clear()
        for name, other in sorted(data["pcs"].items(), key=lambda kv: kv[1].get("seen") or "", reverse=True):
            if name != pc["pc"]:
                self.other_box.addItem(f"{name} (last seen {str(other.get('seen'))[:10]})", name)
        self.other_box.setCurrentIndex(max(0, self.other_box.findData(chosen)))
        self.other_box.blockSignals(False)
        self._show_differences()

    def _fill_feels(self, data: dict) -> None:
        pcs = data["pcs"]
        suggested, why = aim_advice.suggest(pcs)
        self._feel = data["feel"] or suggested
        self._why = why if not data["feel"] else (
            f"Stay on this for about {MIN_ROUNDS} rounds before changing it again. Every PC is matched to it.")
        self.feel_box.clear()
        if data["feel"]:
            self.feel_box.addItem(f"Your choice: {data['feel']['cm']:.1f} cm per full turn", data["feel"])
        if suggested:
            self.feel_box.addItem(f"Suggested: {suggested['cm']:.1f} cm per full turn", "auto")
        for name, pc in pcs.items():
            feel = aim_advice.feel_of(pc)
            if feel:
                self.feel_box.addItem(f"Same as {name}: {feel['cm']:.1f} cm", feel)
        if self._feel:
            for text, factor in (("10% slower", 1.1), ("10% faster", 1 / 1.1)):
                cm = round(self._feel["cm"] * factor, 2)
                self.feel_box.addItem(f"{text} than that: {cm:.1f} cm", {**self._feel, "cm": cm, "from": None})
        self.feel_box.setEnabled(self.feel_box.count() > 0)

    def _feel_chosen(self, _index: int) -> None:
        feel = self.feel_box.currentData()
        pc_setup.set_feel(None if feel == "auto" else feel)
        self._fill_feels(pc_setup.load())
        self._show_plan()

    def _show_plan(self) -> None:
        self.why_label.setText(self._why)
        changes = aim_advice.plan(self._pc, self._feel)
        self._fill(self.plan_table, [[c.name, c.now, c.want, c.why] for c in changes])
        self.apply_button.setEnabled(bool(changes))
        self.apply_button.setText("✔ Set this PC up" if changes else
                                  "✔ This PC is set up" if self._pc.get("dpi") else "✔ Nothing else to change yet")

    def apply(self) -> None:
        changes = aim_advice.plan(self._pc, self._feel)
        ini = {k: v for c in changes for k, v in (c.ini or {}).items()}
        windows = any(c.ini is None for c in changes)
        listed = "\n".join(f"•  {c.name}: {c.now} → {c.want}" for c in changes)
        if QMessageBox.question(self, "Set this PC up", f"Change these on {self._pc['pc']}?\n\n{listed}\n\n"
                                "Siege has to be closed. \"Undo\" puts everything back.") \
                != QMessageBox.StandardButton.Yes:
            return
        def work():
            pc_setup.apply(ini, windows)
            pc_setup.set_feel(self._feel)                               # the other PCs are matched to the same one

        self._write(work, "Done. Start Siege and try it in the shooting range first.")

    def undo(self) -> None:
        self._write(pc_setup.undo, "Put back the way it was.")

    def _write(self, work: Callable, said: str) -> None:
        try:
            work()
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "Nothing was changed", str(e))
            return
        self.refresh()
        QMessageBox.information(self, "Aim & Settings", said)

    # ── Mouse DPI ─────────────────────────────────────────

    def save_dpi(self) -> None:
        if self._pc is None or sensitivity.tool() is None:
            return
        try:
            pc_setup.set_dpi(self._pc, self.dpi_edit.text().strip())
        except ValueError as e:
            self.message.setText(f"DPI not saved: {e}")
            return
        self.dpi_edit.clearFocus()
        self.refresh()

    def measure(self) -> None:
        dialog = PaperDialog(self)
        if dialog.exec() and dialog.dpi:
            self.dpi_edit.setText(str(dialog.dpi))
            self.save_dpi()

    # ── The other PCs ─────────────────────────────────────

    def _show_differences(self) -> None:
        other = pc_setup.load()["pcs"].get(self.other_box.currentData())
        if self._pc is None or other is None:
            self.differ_label.setText("Only this PC has been seen so far. Open the app once on the other PC and it is "
                                      "compared here automatically.")
            self._fill(self.differ_table, [])
            return
        rows = aim_advice.differences(self._pc, other)
        self.differ_label.setText("" if rows else "No differences.")
        self.differ_table.setHorizontalHeaderLabels(["Setting", self._pc["pc"] + " (this PC)", other["pc"]])
        self._fill(self.differ_table, [list(r) for r in rows])

    # ── The player's matches ──────────────────────────────

    def set_match(self, match_id: Optional[int]) -> None:
        """The match picked at the top of the Analysis page."""
        self._match_id = match_id
        if self.isVisible():
            self._show_match()

    def _show_match(self) -> None:
        self.match_label.setText("")
        player = self.player_box.currentData()
        if self._match_id is None or player is None:
            return
        from analysis.match_builder import load_sens
        from database.repositories import Repository
        repo = Repository()
        names = names_of(repo, player)
        rounds = load_sens(repo.db).get(self._match_id) or {}
        sens = match_sensitivity(rounds, names)
        self.match_label.setText(
            f"In the match selected above, {self.player_box.currentText()} played on {sens}." if sens else
            f"The match selected above doesn't show what sensitivity {self.player_box.currentText()} was on.")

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

    def load_results(self) -> None:
        player = self.player_box.currentData()
        if player is None:
            return
        self.results_label.setText("Working…")

        def work():
            from database.repositories import Repository
            return by_setup(Repository(), player)

        self._start("results", work, self._show_results)

    def _show_results(self, rows) -> None:
        if isinstance(rows, Exception):
            self.results_label.setText(f"Couldn't work out the results: {rows}")
            return
        self._loaded = True
        self.results_label.setText("")
        self._fill(self.results_table, [row_cells(r) for r in rows])

    def open_tool(self, page: str) -> None:
        """Hector's SensBridge, opened on this PC's real settings when the DPI is known."""
        if sensitivity.tool() is None:
            self.message.setText("SensBridge isn't in this copy of the app.")
            return
        try:
            if self._pc and self._pc.get("dpi"):
                sensitivity.save_profile(self._pc, self._pc["dpi"])
            sensitivity.open_tool(page)
        except Exception as e:                                          # noqa: BLE001 - shown in the tab
            self.message.setText(f"Couldn't open SensBridge: {e}")
