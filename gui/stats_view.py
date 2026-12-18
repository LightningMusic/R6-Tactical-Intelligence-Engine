"""
The Stats tab: every match in one place, with one row of filters on top. The numbers and what they mean are in
analysis/stats_page.py; this only shows them. Reading the matches happens once, off the window's thread, and again only
when something was imported or changed.
"""
from __future__ import annotations

import threading
from datetime import date, timedelta
from typing import Callable, Optional

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDateEdit, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QPushButton, QScrollArea, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from analysis.stats_page import FEW_ROUNDS, Filters, RoundFacts, Summary, Totals, load_rounds, select, summarize

GREY = QColor("#8c8c8c")
CHOOSE_DATES = -1
KINDS = [("All games", None), ("Scrims (custom lobbies)", "Scrim"), ("Solo (everything else)", "Solo"),
         ("   Ranked", "Ranked"), ("   Unranked", "Unranked"), ("   Quick match", "Quick match"), ("   Other", "Other")]
DATES = [("All time", None), ("Last 7 days", 7), ("Last 30 days", 30), ("Last 90 days", 90),
         ("Choose dates…", CHOOSE_DATES)]
PLAYER_COLUMNS = ["Player", "Rounds", "Rounds won", "Rating", "Kills", "Deaths", "First kills", "First deaths",
                  "Trades", "Deaths avenged", "Clutches won", "Headshots"]
SITE_COLUMNS = ["Map", "Site", "Rounds", "Rounds won", "Won on attack", "Won on defense", "First kills", "First deaths"]
BAN_COLUMNS = ["Banned by", "Operator", "Side", "Games", "Rounds won while banned"]

Cell = tuple[str, float]                    # what it says, and what it sorts by


def pct(v: Optional[float]) -> str:
    return "–" if v is None else f"{v:.0%}"


def share(v: Optional[float], part: int, whole: int) -> Cell:
    return (f"{pct(v)}  ({part} of {whole})" if whole else "–", -1.0 if v is None else v)


def count(n: int) -> Cell:
    return str(n), n


def rating(t: Totals) -> Cell:
    return ("–", -1.0) if t.rating is None else (f"{t.rating:.2f}", t.rating)


def tiles(t: Totals) -> list[tuple[str, str, str]]:
    """(title, number, what it stands on) for the row of numbers on top."""
    return [
        ("Rounds won", pct(t.win_rate), f"{t.won} of {t.decided}"),
        ("Rating", rating(t)[0], "1.00 is average" if t.rated else "no round could be rated"),
        ("Kills and deaths", f"{t.kills} – {t.deaths}", f"{t.kd:.2f} kills a death" if t.kd is not None else "no deaths"),
        ("Opening fights won", pct(t.entry_rate), f"{t.first_kills} first kills, {t.first_deaths} first deaths"),
        ("Trades", str(t.trades), f"own deaths avenged: {t.avenged} of {t.timed_deaths}"),
        ("Clutches won", pct(t.clutch_rate), f"{t.clutches_won} of {t.clutches}"),
        ("Headshot kills", pct(t.headshot_rate), f"{t.headshots} of {t.feed_kills}"),
    ]


def player_cells(name: str, t: Totals) -> list[Cell]:
    return [(name, 0), count(t.rounds), share(t.win_rate, t.won, t.decided), rating(t), count(t.kills), count(t.deaths),
            count(t.first_kills), count(t.first_deaths), count(t.trades),
            share(t.avenged_rate, t.avenged, t.timed_deaths), share(t.clutch_rate, t.clutches_won, t.clutches),
            share(t.headshot_rate, t.headshots, t.feed_kills)]


class _Item(QTableWidgetItem):
    """Sorts by the number behind it, not by its text."""

    def __init__(self, cell: Cell, words: bool):
        super().__init__(cell[0])
        self._key = cell[0].lower() if words else cell[1]
        if not words:
            self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other) -> bool:
        return self._key < other._key


class StatsView(QWidget):
    _loaded = Signal(object, object)                                    # signature, rounds or the error

    def __init__(self, parent: Optional[QWidget] = None, make_repo: Optional[Callable] = None):
        super().__init__(parent)
        self._make_repo = make_repo
        self._signature: Optional[tuple] = None
        self._loading = False
        self._filling = True                                            # the boxes fire while they are being made
        self.rounds: list[RoundFacts] = []
        self.summary: Optional[Summary] = None
        self._loaded.connect(self._on_loaded)
        self._build()
        self._filling = False

    # ── Layout ────────────────────────────────────────────

    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        page = QWidget()
        scroll.setWidget(page)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        self.player_box = self._filter(grid, 0, "Player")
        self.kind_box = self._filter(grid, 1, "Games")
        self.map_box = self._filter(grid, 2, "Map")
        self.site_box = self._filter(grid, 3, "Site", stretch=2)
        self.side_box = self._filter(grid, 4, "Side")
        self.operator_box = self._filter(grid, 5, "Operator")
        self.date_box = self._filter(grid, 6, "Dates")
        self.reset_button = QPushButton("Clear filters")
        self.reset_button.clicked.connect(lambda _c=False: self.reset())
        grid.addWidget(self.reset_button, 1, 7)
        layout.addLayout(grid)
        for text, data in KINDS:
            self.kind_box.addItem(text, data)
        for text, data in (("Both", None), ("Attack", "attack"), ("Defense", "defense")):
            self.side_box.addItem(text, data)
        for text, data in DATES:
            self.date_box.addItem(text, data)

        self.date_row = QWidget()
        row = QHBoxLayout(self.date_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch()
        self.since_edit, self.until_edit = QDateEdit(QDate.currentDate().addMonths(-1)), QDateEdit(QDate.currentDate())
        for word, edit in (("From", self.since_edit), ("to", self.until_edit)):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("MMM d, yyyy")
            edit.dateChanged.connect(lambda _d: self._changed())
            row.addWidget(QLabel(word))
            row.addWidget(edit)
        self.date_row.setVisible(False)
        layout.addWidget(self.date_row)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #aaa;")
        layout.addWidget(self.status)

        tile_row = QHBoxLayout()
        tile_row.setSpacing(10)
        self._tiles: list[tuple[QLabel, QLabel]] = []
        for title, *_ in tiles(Totals()):
            frame = QFrame()
            frame.setObjectName("tile")
            frame.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
            frame.setStyleSheet("#tile { border: 1px solid #3a3a3a; border-radius: 6px; }")
            box = QVBoxLayout(frame)
            box.setSpacing(2)
            labels = [QLabel(title), QLabel("–"), QLabel("")]
            for label, style in zip(labels, ("color: #aaa;", "font-size: 20px; font-weight: bold;",
                                             "color: #999; font-size: 11px;")):
                label.setStyleSheet(style)
                box.addWidget(label)
            labels[2].setWordWrap(True)
            labels[2].setMinimumHeight(30)                              # two lines, so every tile is the same height
            labels[2].setAlignment(Qt.AlignmentFlag.AlignTop)
            tile_row.addWidget(frame, 1)
            self._tiles.append((labels[1], labels[2]))
        layout.addLayout(tile_row)

        from gui.map_view import MapView
        self.map_view = MapView(make_repo=self._make_repo)
        self.map_view.watch.connect(self._watch)
        layout.addWidget(self.map_view)

        self.player_table = self._table(layout, "Players", PLAYER_COLUMNS, words=1)
        self.site_table = self._table(layout, "Sites", SITE_COLUMNS, words=2)
        self.ban_table = self._table(layout, "Bans", BAN_COLUMNS, words=3)
        self.ban_note = QLabel("")
        self.ban_note.setWordWrap(True)
        self.ban_note.setStyleSheet("color: #999;")
        layout.addWidget(self.ban_note)
        note = QLabel(
            f"Click a column to sort by it. Grey rows have fewer than {FEW_ROUNDS} rounds, which is mostly luck. With an "
            "operator chosen, only the rounds where one of you played it count, and only that player's numbers. Random "
            "teammates are never in the player numbers. When the roster was split over both teams of a custom game, the "
            "round counts once for each team. A trade is a kill that avenges a teammate within 4 seconds. A "
            "clutch is being the last one alive with at least one enemy left, even in a 1v5. Rating is how much a player "
            "moved the team's chance of winning; it can't see droning, callouts or what a gadget achieved, so it "
            "underrates support play.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #999;")
        layout.addWidget(note)
        layout.addStretch()

    def _filter(self, grid: QGridLayout, column: int, name: str, stretch: int = 1) -> QComboBox:
        label = QLabel(name)
        label.setStyleSheet("color: #aaa;")
        box = QComboBox()
        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        box.setMinimumContentsLength(6)
        box.currentIndexChanged.connect(lambda _i: self._changed())
        grid.addWidget(label, 0, column)
        grid.addWidget(box, 1, column)
        grid.setColumnStretch(column, stretch)
        return box

    @staticmethod
    def _table(layout, title: str, columns: list[str], words: int) -> QTableWidget:
        label = QLabel(title)
        label.setStyleSheet("font-size: 16px; font-weight: bold;")
        layout.addWidget(label)
        t = QTableWidget(0, len(columns))
        t.setHorizontalHeaderLabels(columns)
        t.setProperty("words", words)                                   # the first columns hold names, not numbers
        t.horizontalHeader().setMinimumSectionSize(64)                  # or a small window squeezes the names away
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        t.horizontalHeader().setSectionResizeMode(words - 1, QHeaderView.ResizeMode.Stretch)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        t.horizontalHeader().setSortIndicator(words, Qt.SortOrder.DescendingOrder)      # most rounds first
        t.setSortingEnabled(True)
        layout.addWidget(t)
        return t

    # ── Reading the matches ───────────────────────────────

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        """Read the matches if anything changed since last time."""
        if self._loading:
            return
        self._loading = True
        if not self.rounds:
            self.status.setText("Reading your matches…")
        known = self._signature

        def work() -> None:
            try:
                if self._make_repo:
                    repo = self._make_repo()
                else:
                    from database.repositories import Repository
                    repo = Repository()
                signature = repo.data_signature()
                result = None if signature == known else load_rounds(repo)
            except Exception as e:                                      # noqa: BLE001 - shown on the page
                signature, result = known, e
            self._loaded.emit(signature, result)

        threading.Thread(target=work, daemon=True, name="StatsLoad").start()

    def _on_loaded(self, signature, result) -> None:
        self._loading = False
        if isinstance(result, Exception):
            self.status.setText(f"Couldn't read the matches: {result}")
            return
        self._signature = signature
        if result is not None:
            self.rounds = result
            self.map_view.forget()
            self._fill_choices()
            self._changed()

    # ── Filters ───────────────────────────────────────────

    def _fill_choices(self) -> None:
        """Fills the boxes from the matches, keeping what was chosen. Sites follow the map, operators the player
        and the side."""
        self._filling = True
        try:
            people = {p.player_id: p.name for r in self.rounds for p in r.players}
            self._offer(self.player_box, "Whole roster", sorted((n, i) for i, n in people.items()))
            self._offer(self.map_box, "All maps", [(m, m) for m in sorted({r.map for r in self.rounds if r.players})])
            on_map, side, who = (b.currentData() for b in (self.map_box, self.side_box, self.player_box))
            sites = sorted({(r.map, r.site) for r in self.rounds if r.players and on_map in (None, r.map)})
            self._offer(self.site_box, "All sites", [(s if on_map else f"{m}: {s}", (m, s)) for m, s in sites])
            self._offer(self.operator_box, "All operators", [(o, o) for o in sorted(
                {p.operator for r in self.rounds if side in (None, r.side) for p in r.players
                 if who in (None, p.player_id)})])
        finally:
            self._filling = False

    @staticmethod
    def _offer(box: QComboBox, everything: str, choices: list[tuple]) -> None:
        kept = box.currentData()
        box.clear()
        box.addItem(everything, None)
        for text, data in choices:
            box.addItem(text, data)
        at = next((i for i, (_t, data) in enumerate(choices, 1) if data == kept), 0)
        box.setCurrentIndex(at)
        box.view().setMinimumWidth(box.view().sizeHintForColumn(0) + 30)

    def filters(self) -> Filters:
        days, since, until = self.date_box.currentData(), None, None
        if days == CHOOSE_DATES:
            since, until = self.since_edit.date().toPython(), self.until_edit.date().toPython()
        elif days:
            since = date.today() - timedelta(days=days)
        return Filters(self.player_box.currentData(), self.kind_box.currentData(), self.map_box.currentData(),
                       self.site_box.currentData(), self.side_box.currentData(), self.operator_box.currentData(),
                       since, until)

    def reset(self) -> None:
        self._filling = True
        for box in (self.player_box, self.kind_box, self.map_box, self.site_box, self.side_box, self.operator_box,
                    self.date_box):
            box.setCurrentIndex(0)
        self._filling = False
        self._changed()

    # ── Showing them ──────────────────────────────────────

    def _changed(self) -> None:
        if self._filling:
            return
        self.date_row.setVisible(self.date_box.currentData() == CHOOSE_DATES)
        if not self.rounds:
            return
        self._fill_choices()
        chosen = self.filters()
        picked = select(self.rounds, chosen)
        s = self.summary = summarize(picked)
        self.map_view.show_for(chosen.map, picked)
        self.status.setText(self._status(s, chosen))
        for (number, under), (_title, value, basis) in zip(self._tiles, tiles(s.total)):
            number.setText(value if s.total.rounds else "–")
            under.setText(basis if s.total.rounds else "")
        self._fill(self.player_table, [(player_cells(n, t), t.rounds) for n, t in s.players])
        self._fill(self.site_table, [([(r.map, 0), (r.site, 0), count(r.both.rounds),
                                       share(r.both.win_rate, r.both.won, r.both.decided),
                                       share(r.attack.win_rate, r.attack.won, r.attack.decided),
                                       share(r.defense.win_rate, r.defense.won, r.defense.decided),
                                       count(r.both.first_kills), count(r.both.first_deaths)], r.both.rounds)
                                     for r in s.sites])
        b = s.bans
        self._fill(self.ban_table, [([(who, 0), (row.operator, 0), (row.side.capitalize(), 0), count(row.games),
                                      share(row.win_rate, row.won, row.decided)], row.decided)
                                    for who, rows in (("Them", b.theirs), ("Us", b.ours)) for row in rows])
        self.ban_note.setText(self._ban_note(b))

    @staticmethod
    def _ban_note(b) -> str:
        if not b.games:
            return ""
        if not b.read:
            return ("None of these games has its bans read yet. They are read from the replay when a match is imported; "
                    "older matches need a re-read.")
        text = (f"Bans read for {b.read} of {b.games} game{'s' * (b.games != 1)}; {b.with_bans} had bans (quick matches "
                "have none). An operator counts once a game, however often it was banned in it. In ranked each team "
                "bans one a round; in custom games each team bans two at the start of a half and one more after its "
                "third round; the bans start again when the sides swap. \"Rounds won while banned\" counts the rounds "
                "the ban was in force. The map vote isn't in the replay.")
        return text

    def _watch(self, match_id: int, round_number: int, t: float, floors) -> None:
        """A dot on the map was double-clicked: that round's replay, a few seconds before the moment."""
        from gui.replay_launch import open_replay
        repo = self._make_repo() if self._make_repo else None
        if repo is None:
            from database.repositories import Repository
            repo = Repository()
        open_replay(self, repo, match_id, round_number, max(0.0, t - 5.0), floors)

    def _status(self, s: Summary, f: Filters) -> str:
        if not s.total.rounds:
            return "No rounds fit these filters. Take one off, or press Clear filters."
        text = (f"{s.total.rounds} round{'s' * (s.total.rounds != 1)} in "
                f"{s.matches} match{'es' * (s.matches != 1)}.")
        if s.total.rounds < FEW_ROUNDS:
            text += " That is very few, so these numbers are mostly luck."
        untyped = {r.match_id for r in self.rounds if r.kind is None and r.players}
        if f.kind and untyped:
            text += (f" {len(untyped)} match{'es have' if len(untyped) != 1 else ' has'} no game type saved, so "
                     f"{'they only count' if len(untyped) != 1 else 'it only counts'} under All games.")
        return text

    @staticmethod
    def _fill(table: QTableWidget, rows: list[tuple[list[Cell], int]]) -> None:
        table.setSortingEnabled(False)                                  # or rows move while they are being written
        table.setRowCount(len(rows))
        for i, (cells, rounds) in enumerate(rows):
            for j, cell in enumerate(cells):
                item = _Item(cell, words=j < table.property("words"))
                if rounds < FEW_ROUNDS:
                    item.setForeground(GREY)
                table.setItem(i, j, item)
        table.setSortingEnabled(True)
        height = table.horizontalHeader().sizeHint().height() + 4 + sum(table.rowHeight(i) for i in range(len(rows)))
        table.setFixedHeight(height + table.horizontalScrollBar().sizeHint().height())
