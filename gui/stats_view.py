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

from analysis.stats_page import (FEW_ROUNDS, MOMENT_KINDS, Filters, Moment, RoundFacts, Summary, Totals, load_rounds,
                                 moments, select, summarize)

GREY = QColor("#8c8c8c")
CHOOSE_DATES = -1
KINDS = [("All games", None), ("Scrims (custom lobbies)", "Scrim"), ("Solo (everything else)", "Solo"),
         ("   Ranked", "Ranked"), ("   Unranked", "Unranked"), ("   Quick match", "Quick match"), ("   Other", "Other"),
         ("Practice (custom game alone, not counted elsewhere)", "Practice")]
DATES = [("All time", None), ("Last 7 days", 7), ("Last 30 days", 30), ("Last 90 days", 90),
         ("Choose dates…", CHOOSE_DATES)]
PLAYER_COLUMNS = ["Player", "Rounds", "Rounds won", "Rating", "Kills", "Deaths", "First kills", "First deaths",
                  "Trades", "Deaths avenged", "Clutches won", "Headshots", "Team kills", "Carried the defuser"]
SITE_COLUMNS = ["Map", "Site", "Rounds", "Rounds won", "Won on attack", "Won on defense", "First kills", "First deaths"]
BAN_COLUMNS = ["Banned by", "Operator", "Side", "Games", "Rounds won while banned"]
SHOOTING_COLUMNS = ["Player", "Rounds read", "Shots a round", "Shots that hit", "Damage a shot", "Damage a round",
                    "Damage to teammates"]
GUN_COLUMNS = ["Player", "Gun", "Rounds", "Shots", "Shots that hit", "Damage a shot", "Everyone else with it: hit"]
UTILITY_COLUMNS = ["Player", "Rounds read", "Secondaries used a round", "Rounds with one used", "In the prep phase",
                   "Used most", "Damage done", "Kills", "Walls and floors opened"]
ABILITY_COLUMNS = ["Player", "Rounds read", "Uses a round", "Rounds with one used", "In the prep phase", "Used most",
                   "Damage done", "Kills", "Walls and floors opened"]
COMMS_COLUMNS = ["Player", "Rounds with comms", "Lines a round", "Words a round", "Share of the talking",
                 "Enemy callouts"]
FIGHT_COLUMNS = ["Player", "Rounds read", "Fights a round", "Hit first: won", "Hit first: lost", "Hit second: won",
                 "Hit second: lost"]
DEATH_COLUMNS = ["Player", "Deaths read", "Hadn't hit the killer", "Within 25 s of own kill", "Team 2+ ahead",
                 "To the last enemy, team ahead", "Traded within 5 s", "Re-peeks"]
EVERYONE_ELSE = "Everyone else in these rounds"
MOMENT_COLUMNS = ["Date", "Map", "Round", "When", "What", "Recording", "", ""]
MOST_MOMENTS = 200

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


def per(v: Optional[float], digits: int = 1) -> Cell:
    return ("–", -1.0) if v is None else (f"{v:.{digits}f}", v)


def shooting_cells(name: str, t: Totals) -> list[Cell]:
    return [(name, 0), count(t.fire_rounds), per(t.shots_per_round), share(t.hit_rate, t.hits, t.damage_shots),
            per(t.damage_per_shot, 2), per(t.damage_per_round, 0),
            count(t.friendly_damage) if t.fire_rounds else ("–", -1.0)]


def utility_cells(name: str, t: Totals) -> list[Cell]:
    n = t.utility_rounds
    top = sorted(t.utility_by.items(), key=lambda kv: -kv[1])[:2]
    return [(name, 0), count(n), per(t.utility_used / n if n else None, 2),
            share(t.utility_any / n if n else None, t.utility_any, n),
            share(t.utility_prep / t.utility_used if t.utility_used else None, t.utility_prep, t.utility_used),
            (", ".join(f"{g} {k}" for g, k in top) if top else "–", top[0][1] if top else -1.0),
            count(t.utility_damage) if n else ("–", -1.0), count(t.utility_kills) if n else ("–", -1.0),
            count(t.utility_opened) if n else ("–", -1.0)]


def ability_cells(name: str, t: Totals) -> list[Cell]:
    n = t.ability_rounds
    top = sorted(t.ability_by.items(), key=lambda kv: -kv[1])[:2]
    return [(name, 0), count(n), per(t.ability_used / n if n else None, 2),
            share(t.ability_any / n if n else None, t.ability_any, n),
            share(t.ability_prep / t.ability_used if t.ability_used else None, t.ability_prep, t.ability_used),
            (", ".join(f"{g} {k}" for g, k in top) if top else "–", top[0][1] if top else -1.0),
            count(t.ability_damage) if n else ("–", -1.0), count(t.ability_kills) if n else ("–", -1.0),
            count(t.ability_opened) if n else ("–", -1.0)]


def gun_cells(g) -> list[Cell]:
    return [(g.player, 0), (g.gun, 0), count(g.rounds), count(g.shots), share(g.hit_rate, g.hits, g.damage_shots),
            per(g.damage_per_shot, 2), share(g.others_hit_rate, g.others_hits, g.others_shots)]


def fight_cells(name: str, t: Totals) -> list[Cell]:
    f = t.fights
    return [(name, 0), count(t.fight_rounds), per(t.fights_per_round, 2)] + [
        share(t.fight_rate(k), f[k], f[k.split("_")[0] + "_n"])
        for k in ("first_won", "first_lost", "second_won", "second_lost")]


def death_cells(name: str, t: Totals) -> list[Cell]:
    n = t.fight_deaths
    return [(name, 0), count(n)] + [share(v / n if n else None, v, n) for v in (
        t.died_no_hit, t.died_after_kill, t.died_ahead2, t.died_last_enemy, t.died_traded, t.repeeks)]


def comms_cells(name: str, t: Totals, all_talk: float) -> list[Cell]:
    return [(name, 0), count(t.comms_rounds), per(t.lines_per_round), per(t.words_per_round),
            (pct(t.talk_seconds / all_talk) if all_talk and t.comms_rounds else "–",
             t.talk_seconds / all_talk if all_talk and t.comms_rounds else -1.0),
            count(t.callouts)]


def when(t: float) -> str:
    """Seconds into a round, as the time since its prep began."""
    s = max(0, int(t))
    return f"{s // 60}:{s % 60:02d} in"


def hms(seconds: float) -> str:
    s = max(0, int(seconds))
    h, rem = divmod(s, 3600)
    return f"{h}:{rem // 60:02d}:{rem % 60:02d}" if h else f"{rem // 60}:{rem % 60:02d}"


def player_cells(name: str, t: Totals) -> list[Cell]:
    return [(name, 0), count(t.rounds), share(t.win_rate, t.won, t.decided), rating(t), count(t.kills), count(t.deaths),
            count(t.first_kills), count(t.first_deaths), count(t.trades),
            share(t.avenged_rate, t.avenged, t.timed_deaths), share(t.clutch_rate, t.clutches_won, t.clutches),
            share(t.headshot_rate, t.headshots, t.feed_kills), count(t.team_kills),
            # of the attack rounds where the replay says who carried it first (integration/defuser_carrier.py)
            share(t.carried / t.carry_rounds if t.carry_rounds else None, t.carried, t.carry_rounds)]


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
    _comms_fetched = Signal(object)

    def __init__(self, parent: Optional[QWidget] = None, make_repo: Optional[Callable] = None):
        super().__init__(parent)
        self._make_repo = make_repo
        self._signature: Optional[tuple] = None
        self._loading = False
        self._filling = True                                            # the boxes fire while they are being made
        self.rounds: list[RoundFacts] = []
        self.summary: Optional[Summary] = None
        self.picked: list[RoundFacts] = []
        self.recordings_dir = None                                     # set by the first read; tests set their own
        self._segments: list = []
        self._comms_tried = False
        self._comms_fetching = False
        self._loaded.connect(self._on_loaded)
        self._comms_fetched.connect(self._on_comms_fetched)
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

        self.shooting_table = self._table(layout, "Shooting", SHOOTING_COLUMNS, words=1)
        self.gun_table = self._table(layout, "Guns", GUN_COLUMNS, words=2)
        self.shooting_note = self._note(layout)
        self.utility_table = self._table(layout, "Utility", UTILITY_COLUMNS, words=1)
        self.utility_note = self._note(layout)
        self.ability_table = self._table(layout, "Abilities", ABILITY_COLUMNS, words=1)
        self.ability_note = self._note(layout)
        self.fight_table = self._table(layout, "Fights", FIGHT_COLUMNS, words=1)
        self.death_table = self._table(layout, "How they died", DEATH_COLUMNS, words=1)
        self.fight_note = self._note(layout)
        self.comms_table = self._table(layout, "Comms", COMMS_COLUMNS, words=1)
        comms_row = QHBoxLayout()
        self.comms_note = QLabel("")
        self.comms_note.setWordWrap(True)
        self.comms_note.setStyleSheet("color: #999;")
        comms_row.addWidget(self.comms_note, 1)
        self.comms_button = QPushButton("Get comms from the server")
        self.comms_button.clicked.connect(lambda _c=False: self.fetch_comms())
        comms_row.addWidget(self.comms_button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(comms_row)

        title = QLabel("Moments")
        title.setStyleSheet("font-size: 16px; font-weight: bold;")
        layout.addWidget(title)
        pick = QHBoxLayout()
        self.moment_box = QComboBox()
        for kind in MOMENT_KINDS:
            self.moment_box.addItem(kind, kind)
        self.moment_box.currentIndexChanged.connect(lambda _i: self._fill_moments())
        pick.addWidget(self.moment_box)
        self.moment_count = QLabel("")
        self.moment_count.setStyleSheet("color: #aaa;")
        pick.addWidget(self.moment_count, 1)
        layout.addLayout(pick)
        self.moment_table = QTableWidget(0, len(MOMENT_COLUMNS))
        self.moment_table.setHorizontalHeaderLabels(MOMENT_COLUMNS)
        self.moment_table.verticalHeader().setVisible(False)
        self.moment_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.moment_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.moment_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.moment_table.setMinimumHeight(260)
        layout.addWidget(self.moment_table)
        self.moment_note = self._note(layout)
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

    @staticmethod
    def _note(layout) -> QLabel:
        label = QLabel("")
        label.setWordWrap(True)
        label.setStyleSheet("color: #999;")
        layout.addWidget(label)
        return label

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
        if not self._comms_tried:
            self.fetch_comms(quiet=True)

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
                if result is not None:
                    self._segments = self._find_recordings()
            except Exception as e:                                      # noqa: BLE001 - shown on the page
                signature, result = known, e
            self._loaded.emit(signature, result)

        threading.Thread(target=work, daemon=True, name="StatsLoad").start()

    def _find_recordings(self) -> list:
        """The recordings in the app's recordings folder, each with when it started and ended."""
        try:
            from analysis.vod_index import recordings_in
            if self.recordings_dir is None:
                from app.config import RECORDINGS_DIR
                self.recordings_dir = RECORDINGS_DIR
            return recordings_in(self.recordings_dir)
        except Exception:                                               # noqa: BLE001 - no recordings is fine
            return []

    def fetch_comms(self, quiet: bool = False) -> None:
        """Copies the comms from the server (integration/server_comms.py), then reads the matches again."""
        if self._comms_fetching:
            return
        self._comms_tried = self._comms_fetching = True
        self.comms_button.setEnabled(False)
        self.comms_button.setText("Getting comms…")

        def work() -> None:
            try:
                from integration import server_comms
                repo = self._make_repo() if self._make_repo else None
                result = server_comms.fetch(repo.db if repo is not None else None)
            except Exception as e:                                      # noqa: BLE001 - shown on the page
                result = {"error": str(e)}
            result["quiet"] = quiet
            try:
                self._comms_fetched.emit(result)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="CommsFetch").start()

    def _on_comms_fetched(self, result: dict) -> None:
        self._comms_fetching = False
        self.comms_button.setEnabled(True)
        self.comms_button.setText("Get comms from the server")
        if "error" in result:
            self.comms_button.setToolTip(result["error"])
            if not result.get("quiet"):
                self.comms_note.setText(result["error"])
            return
        self.comms_button.setToolTip(f"Comms for {result['matches']} matches copied from the server "
                                     f"({result['lines']} lines).")
        self._signature = None                                          # comms don't change the signature
        self.refresh()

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
        self._fill(self.shooting_table, [(shooting_cells(n, t), t.fire_rounds) for n, t in s.players])
        self._fill(self.gun_table, [(gun_cells(g), g.rounds) for g in s.guns], most=12)
        self.shooting_note.setText(self._shooting_note(s.total))
        self._fill(self.utility_table, [(utility_cells(n, t), t.utility_rounds) for n, t in s.players])
        self.utility_note.setText(self._utility_note(s.total))
        self._fill(self.ability_table, [(ability_cells(n, t), t.ability_rounds) for n, t in s.players])
        self.ability_note.setText(self._ability_note(s.total))
        fought = [(fight_cells(n, t), t.fight_rounds) for n, t in s.players]
        if s.fight_others.fight_rounds:
            fought.append((fight_cells(EVERYONE_ELSE, s.fight_others), s.fight_others.fight_rounds))
        self._fill(self.fight_table, fought)
        self._fill(self.death_table, [(death_cells(n, t), t.fight_rounds) for n, t in s.players])
        self.fight_note.setText(self._fight_note(s.total))
        all_talk = sum(t.talk_seconds for _n, t in s.players)
        self._fill(self.comms_table, [(comms_cells(n, t, all_talk), t.comms_rounds) for n, t in s.players])
        self.comms_note.setText(self._comms_note(s.total))
        self.picked = picked
        self._fill_moments()

    @staticmethod
    def _shooting_note(t: Totals) -> str:
        if not t.rounds:
            return ""
        if not t.fire_rounds:
            return "None of these rounds has its shots read yet. They are read from the replay when a match is imported."
        return ("Shots, hits and damage are read from the replay. A hit is a shot that took health off someone; the "
                "replay doesn't say who fired the bullet that did it, so it is matched to whoever was shooting at that "
                "player just before, which picks the wrong shooter about one time in ten. Compare a player with "
                "everyone else on the same gun, not one gun with another: a slug hits harder and less often than an SMG "
                "round, and shots at gadgets, walls and hatches count as shots too. Damage to teammates is counted where the "
                "kill feed shows a teammate killing them: the kill and that teammate's hits on them in the 10 seconds "
                "before. Friendly hits that don't end in a team kill aren't counted yet, and none of it is in the damage "
                "dealt.")

    @staticmethod
    def _utility_note(t: Totals) -> str:
        if not t.rounds:
            return ""
        if not t.utility_rounds:
            return ("None of these rounds has its secondary gadgets read yet. They are read from the replay when a match "
                    "is imported.")
        return ("Secondary gadgets (wire, shields, cameras, alarms, grenades, Nitro Cells, claymores...) are read from "
                "the replay: each charge is its own object there, and the round records it being thrown or set down. "
                "A round counts only when the operator played has its gadgets in the replay's id list; operators "
                "without one yet are left out rather than shown as using nothing. The prep phase is the first 45 "
                "seconds. Damage done and kills are the hits where the gadget sat at the victim when it went off and no "
                "shot was right beside the hit in the replay (a hit beside a shot stays with the gun). Walls and floors "
                "opened are the surfaces the replay says that gadget broke. Keeping a space shut (wire, shields) isn't "
                "counted yet.")

    @staticmethod
    def _ability_note(t: Totals) -> str:
        if not t.rounds:
            return ""
        if not t.ability_rounds:
            return ("None of these rounds has its operators' abilities read yet. They are read from the replay when a "
                    "match is imported (or re-read).")
        return ("Abilities that are objects in the replay (Bandit's batteries, Kaid's claws, Mute's jammers, Thermite's "
                "charges, Castle's panels, drones like Echo's and Twitch's, ...) are read the same way as secondaries: "
                "each charge has its operator's own id, and the round records it being set down, thrown or launched. "
                "Abilities that leave no object (Blitz's flashes, Finka's surges, Lion's and Jackal's scans, Oryx's "
                "dashes, ...) are counted from the operator's charge counter instead, one use per charge spent, and "
                "abilities switched on (Vigil's cloak, Caveira's Silent Step, Nøkk, Iana, Solis, Solid Snake, Clash) "
                "from their ability's meter, one use each time it drained. 61 operators' abilities are read so far; a "
                "round on one without a reading yet (Montagne's shield, Glaz's scope, Warden, IQ, Pulse...) is left "
                "out rather than shown as using nothing. One its owner picked up again (a Razorbloom, Kaid's claw, Ela's "
                "mine, Valkyrie's camera, Fenrir's mine) is not a use: throwing it again is. "
                "Damage done is what the ability's own object did where it lay (Thorn's Razorbloom, Smoke's gas, Lesion's "
                "Gu, Kapkan's device, Denari's lasers, Frost's mat, Aruni's gate, Ash's round, Zofia's lifeline: 110 of "
                "145 such hits went to the right player when checked against stats.cc). Goyo's fire counts for whoever set "
                "his canister off, as the game does: often an attacker's explosive, sometimes burning their own team. "
                "Also what the charge counter's timing "
                "credits for Fuze, Flores and Twitch; matches read before this was added show less. Walls and floors "
                "opened are the surfaces the replay says it broke.")

    @staticmethod
    def _fight_note(t: Totals) -> str:
        if not t.rounds:
            return ""
        if not t.fight_rounds:
            return ("None of these rounds has its fights read yet. They are read from the replay when a match is imported; "
                    "older matches need a re-read.")
        return ("A fight is the bullets two opponents trade with no gap of more than 3 seconds; whoever puts the other "
                "down or kills them by 2 seconds after the last bullet won it, and a fight nobody goes down in is neither "
                "won nor lost. Hit first means landing the fight's first bullet. Everything is read from the replay's "
                "own health readings and kill feed, so a fight where every bullet missed isn't seen, and a hit given to "
                "the wrong shooter (about one in twenty) can move a fight. A re-peek is dying to someone you had already "
                "fought that round, in an earlier fight. \"Team 2+ ahead\" and \"the last enemy\" count the players alive "
                "just before the death. Each kind has a list under Moments.")

    @staticmethod
    def _comms_note(t: Totals) -> str:
        if not t.rounds:
            return ""
        if not t.comms_rounds:
            return ("None of these rounds has comms. Comms come from the server, which builds them from the recordings "
                    "this app uploads; press the button to copy them.")
        text = ("Comms are transcribed on the server from the session recordings, so a quiet player may also be one whose "
                "mic wasn't picked up, and a mic that hears the room can count other people's words. An enemy callout is "
                "a line that says where an enemy is or what they did.")
        if t.openings_checked:
            text += (f" The enemy's opening pick was called out before it in {t.openings_called} of "
                     f"{t.openings_checked} rounds ({pct(t.called_rate)}).")
        return text

    def _fill_moments(self) -> None:
        kind = self.moment_box.currentData()
        found = moments(self.picked, kind) if kind else []
        shown = found[:MOST_MOMENTS]
        table = self.moment_table
        table.clearContents()                                           # drops the last list's buttons too
        table.setRowCount(len(shown))
        placed = 0
        for i, m in enumerate(shown):
            at = self._spot(m)
            placed += at is not None
            cells = [m.day.strftime("%b %d, %Y") if m.day else "?", m.map, f"R{m.round_number}", when(m.t), m.what,
                     f"{at[0].stem}, {hms(at[1])}" if at else "not recorded"]
            for j, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if j == 5 and at is None:
                    item.setForeground(GREY)
                table.setItem(i, j, item)
            watch = QPushButton("Watch")
            watch.setEnabled(at is not None)
            watch.setToolTip("Play your recording from a few seconds before this." if at else
                             "No recording on this PC covers this round.")
            watch.clicked.connect(lambda _c=False, m=m: self._watch_moment(m))
            replay = QPushButton("Replay")
            replay.setToolTip("Watch the round's movement on the map from a few seconds before this.")
            replay.clicked.connect(lambda _c=False, m=m: self._watch(m.match_id, m.round_number, m.t, None))
            table.setCellWidget(i, 6, watch)
            table.setCellWidget(i, 7, replay)
        more = f" (the newest {MOST_MOMENTS} are listed)" if len(found) > MOST_MOMENTS else ""
        self.moment_count.setText(f"{len(found)} in these rounds{more}." if found else "None in these rounds.")
        self.moment_note.setText(
            f"{placed} of the {len(shown)} listed are in a recording on this PC. Watch plays it from five seconds before "
            "the moment. Recordings made from 11 to 16 December 2026 have sound but no picture: OBS wasn't recording "
            "the game then. Replay shows the round on the map, from the replay file." if shown else "")

    def _spot(self, m: Moment):
        from analysis.vod_index import spot
        return spot(m.started, m.t, self._segments)

    def _watch_moment(self, m: Moment) -> None:
        at = self._spot(m)
        if at is None:
            return
        from gui.video_player import open_recording
        said = open_recording(self, self.recordings_dir, at[0].name, at[1],
                              f"{m.map}, round {m.round_number}, {when(m.t)}: {m.what}")
        if said:
            self.moment_note.setText(said)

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
    def _fill(table: QTableWidget, rows: list[tuple[list[Cell], int]], most: Optional[int] = None) -> None:
        """Writes the rows; the table grows to show them all, or `most` of them with a scroll bar for the rest."""
        table.setSortingEnabled(False)                                  # or rows move while they are being written
        table.setRowCount(len(rows))
        for i, (cells, rounds) in enumerate(rows):
            for j, cell in enumerate(cells):
                item = _Item(cell, words=j < table.property("words"))
                if rounds < FEW_ROUNDS:
                    item.setForeground(GREY)
                table.setItem(i, j, item)
        table.setSortingEnabled(True)
        seen = len(rows) if most is None else min(most, len(rows))
        table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if seen < len(rows)
                                         else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        height = table.horizontalHeader().sizeHint().height() + 4 + sum(table.rowHeight(i) for i in range(seen))
        table.setFixedHeight(height + table.horizontalScrollBar().sizeHint().height())
