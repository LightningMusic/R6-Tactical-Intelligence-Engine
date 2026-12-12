"""
gui/dashboard_view.py

Landing dashboard: team form, maps, operators, players, and whether the
server and the upload queue are healthy. Data is loaded on a worker thread
and only when the database has actually changed, so switching to this tab
never freezes the window.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from typing import Optional

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QPushButton,
    QScrollArea, QSizePolicy, QStyledItemDelegate, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

BG = "#0f1115"
PANEL = "#171a21"
PANEL_ALT = "#1b1f27"
BORDER = "#262b35"
TEXT = "#e6e8ec"
MUTED = "#8a93a3"
FAINT = "#5b6474"
GREEN = "#3ecf8e"
RED = "#ef5b5b"
AMBER = "#f2b84b"
BLUE = "#5b9cf2"
ORANGE = "#f28b4b"
PURPLE = "#a47cf2"

_RATE_ROLE = Qt.ItemDataRole.UserRole + 1


def _pct(v: Optional[float]) -> str:
    return "—" if v is None else f"{v:.0%}"


def _rate_color(v: Optional[float]) -> str:
    if v is None:
        return MUTED
    return GREEN if v >= 0.55 else RED if v < 0.45 else AMBER


# ─────────────────────────────────────────────────────────────────────────────
# SMALL WIDGETS
# ─────────────────────────────────────────────────────────────────────────────

class _Card(QFrame):
    def __init__(self, title: str, accent: str = GREEN, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.setStyleSheet(
            f"#card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; "
            f"border-top: 3px solid {accent}; }}"
        )
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(2)
        t = QLabel(title.upper())
        t.setStyleSheet(f"color: {MUTED}; font-size: 10px; font-weight: 600; letter-spacing: 1px; border: none;")
        self._value = QLabel("—")
        self._value.setStyleSheet(f"color: {TEXT}; font-size: 26px; font-weight: 700; border: none;")
        self._sub = QLabel("")
        self._sub.setStyleSheet(f"color: {FAINT}; font-size: 11px; border: none;")
        lay.addWidget(t)
        lay.addWidget(self._value)
        lay.addWidget(self._sub)

    def set(self, value: str, sub: str = "", color: str = TEXT) -> None:
        self._value.setText(value)
        self._value.setStyleSheet(f"color: {color}; font-size: 26px; font-weight: 700; border: none;")
        self._sub.setText(sub)


class _Pill(QLabel):
    def set_state(self, text: str, color: str) -> None:
        self.setText(f"●  {text}")
        self.setStyleSheet(
            f"color: {color}; background: {PANEL}; border: 1px solid {BORDER}; "
            f"border-radius: 11px; padding: 3px 10px; font-size: 11px; font-weight: 600;"
        )


class _FormStrip(QWidget):
    """Last-10 results as coloured tiles, oldest on the left."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._form: list[str] = []
        self.setFixedHeight(30)
        self.setMinimumWidth(10 * 30)

    def set_form(self, form: list[str]) -> None:
        self._form = form
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        size, gap = 26, 5
        for i, res in enumerate(self._form):
            r = QRectF(i * (size + gap), 2, size, size)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(GREEN if res == "win" else RED))
            p.drawRoundedRect(r, 6, 6)
            p.setPen(QColor("#0b0d10"))
            f = p.font()
            f.setBold(True)
            p.setFont(f)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "W" if res == "win" else "L")
        if not self._form:
            p.setPen(QColor(FAINT))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, "No decided matches yet")


class _Sparkline(QWidget):
    """TPS per match, dots coloured by the match result."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []
        self.setMinimumHeight(110)
        self.setStyleSheet(f"background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px;")

    def set_rows(self, rows: list[dict]) -> None:
        self._rows = rows
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(BORDER), 1))
        p.setBrush(QColor(PANEL))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        vals = [r["tps"] for r in self._rows]
        if len(vals) < 2:
            p.setPen(QColor(FAINT))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Trend appears after 2+ matches")
            return
        left, right, top, bottom = 44, 14, 14, 20
        w = self.width() - left - right
        h = self.height() - top - bottom
        lo, hi = min(vals), max(vals)
        if hi - lo < 1e-9:
            lo, hi = lo - 0.05, hi + 0.05

        def pt(i: int, v: float) -> QPointF:
            return QPointF(left + w * i / (len(vals) - 1), top + h * (1 - (v - lo) / (hi - lo)))

        p.setPen(QColor(FAINT))
        f = p.font()
        f.setPointSize(8)
        p.setFont(f)
        for v in (lo, hi):
            p.drawText(QRectF(0, pt(0, v).y() - 8, left - 6, 16),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{v:.2f}")
        path = QPainterPath(pt(0, vals[0]))
        for i, v in enumerate(vals[1:], 1):
            path.lineTo(pt(i, v))
        p.setPen(QPen(QColor(PURPLE), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        for i, r in enumerate(self._rows):
            p.setBrush(QColor(GREEN if r["result"] == "win" else RED))
            p.drawEllipse(pt(i, r["tps"]), 3.5, 3.5)


class _RateBarDelegate(QStyledItemDelegate):
    """Draws a thin win-rate bar under cells that carry a rate."""

    def paint(self, painter, option, index) -> None:  # type: ignore[override]
        rate = index.data(_RATE_ROLE)
        if rate is not None:
            painter.save()
            r = option.rect.adjusted(8, option.rect.height() - 6, -8, -3)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(BORDER))
            painter.drawRoundedRect(r, 1.5, 1.5)
            filled = QRectF(r)
            filled.setWidth(r.width() * max(0.0, min(1.0, rate)))
            painter.setBrush(QColor(_rate_color(rate)))
            painter.drawRoundedRect(filled, 1.5, 1.5)
            painter.restore()
        super().paint(painter, option, index)


# ─────────────────────────────────────────────────────────────────────────────
# BACKGROUND LOADING
# ─────────────────────────────────────────────────────────────────────────────

class _Signals(QObject):
    data_ready = Signal(object)
    data_failed = Signal(str)
    status_ready = Signal(object)


def _load_events_by_match(repo, match_ids: list) -> dict:
    """{match_id: {round_number: events}} for all matches in one query — feeds the KOST Trade component."""
    out: dict = {}
    if not match_ids:
        return out
    try:
        marks = ",".join("?" * len(match_ids))
        with repo.db.get_connection() as conn:
            rows = conn.execute(
                f"SELECT match_id, metric_name, metric_text FROM derived_metrics "
                f"WHERE match_id IN ({marks}) AND metric_name LIKE 'round_%_events' "
                f"AND metric_text IS NOT NULL", list(match_ids)).fetchall()
        for r in rows:
            try:
                rn = int(str(r["metric_name"]).split("_")[1])
                out.setdefault(r["match_id"], {})[rn] = json.loads(r["metric_text"])
            except (ValueError, IndexError, TypeError):
                continue
    except Exception:
        pass
    return out


def _load_shots_by_match(repo, match_ids: list) -> dict:
    """{match_id: {round_number: shot payload}} for the shots-per-kill column.

    Reads the round_<n>_shots metrics -- one small blob a round, decoded in one query for every
    match on the board. Rounds that were never decoded are simply absent, which the column renders
    as "not measured" rather than zero.
    """
    out: dict = {}
    if not match_ids:
        return out
    try:
        from integration.positions import decode_blob
        marks = ",".join("?" * len(match_ids))
        with repo.db.get_connection() as conn:
            rows = conn.execute(
                f"SELECT match_id, metric_name, metric_text FROM derived_metrics "
                f"WHERE match_id IN ({marks}) AND metric_name LIKE 'round_%_shots' "
                f"AND metric_text IS NOT NULL", list(match_ids)).fetchall()
        for r in rows:
            try:
                shots = decode_blob(r["metric_text"]) or {}
                if not shots:
                    continue
                rn = int(str(r["metric_name"]).split("_")[1])
                out.setdefault(r["match_id"], {})[rn] = shots
            except (ValueError, IndexError, TypeError):
                continue
    except Exception:
        pass
    return out


def _team_name_aliases(repo) -> dict:
    """{canonical-name-lower: {raw-username-lower}} so KOST's trade component can match the kill feed's
    usernames to a linked player's display name."""
    out: dict = {}
    try:
        for p in repo.get_team_players_with_aliases():
            out[str(p["name"]).strip().lower()] = {str(a).strip().lower() for a in (p.get("aliases") or [])}
    except Exception:
        pass
    return out


def _load_dashboard(force: bool, last_signature) -> dict:
    from analysis.dashboard_stats import build_dashboard
    from database.repositories import Repository

    repo = Repository()
    sig = repo.data_signature()
    if not force and sig == last_signature:
        return {"unchanged": True, "signature": sig}
    matches = repo.get_all_matches_full()
    roster = [(p.player_id, p.name) for p in repo.get_team_players()]
    match_ids = [m.match_id for m in matches]
    events_by_match = _load_events_by_match(repo, match_ids)
    name_aliases = _team_name_aliases(repo)
    shots_by_match = _load_shots_by_match(repo, match_ids)
    vm = build_dashboard(matches, {pid for pid, _ in roster}, roster, events_by_match, name_aliases,
                         shots_by_match)
    vm["roster"] = roster
    vm["unlinked"] = repo.get_frequent_unlinked_players()
    vm["signature"] = sig
    return vm


def _load_connection_status() -> dict:
    from app.config import settings
    from app.upload_queue import QUEUE_FILE
    from app.uploader import SessionUploader

    status: dict = {"configured": bool(settings.SERVER_URL) and settings.ANALYSIS_MODE != "local"}
    if status["configured"]:
        res = SessionUploader().test_connection()
        status["online"] = res.success
        status["error"] = res.error
    counts = {"uploaded": 0, "waiting": 0, "failed": 0}
    try:
        data = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
        items = data.get("items", data) if isinstance(data, dict) else data
        items = list(items.values()) if isinstance(items, dict) else items
        for it in items:
            st = it.get("package_status")
            if st == "uploaded":
                counts["uploaded"] += 1
            elif st == "upload_failed":
                counts["failed"] += 1
            elif st in ("pending_upload", "uploading", "partial_data"):
                counts["waiting"] += 1
    except (OSError, ValueError):
        pass
    status["queue"] = counts
    return status


# ─────────────────────────────────────────────────────────────────────────────
# DASHBOARD VIEW
# ─────────────────────────────────────────────────────────────────────────────

class DashboardView(QWidget):
    STATUS_INTERVAL_MS = 60_000
    PLAYER_ROWS = 12

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._vm: dict = {}
        self._signature = None
        self._loading = False
        self._checking = False
        self._signals = _Signals(self)
        self._signals.data_ready.connect(self._on_data)
        self._signals.data_failed.connect(self._on_failed)
        self._signals.status_ready.connect(self._on_status)
        self._build_ui()

        self._status_timer = QTimer(self)
        self._status_timer.setInterval(self.STATUS_INTERVAL_MS)
        self._status_timer.timeout.connect(self._check_connection)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        QTimer.singleShot(0, lambda: self.refresh(force=False))
        self._check_connection()
        self._status_timer.start()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        super().hideEvent(event)
        self._status_timer.stop()

    # ─────────────────────────────────────────────────────────────────────────
    # UI BUILD
    # ─────────────────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        self.setStyleSheet(f"DashboardView {{ background: {BG}; }}")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("dashContent")
        content.setStyleSheet(f"#dashContent {{ background: {BG}; }} QLabel {{ color: {TEXT}; }}")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(24, 20, 24, 28)
        lay.setSpacing(16)

        # Header
        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        title = QLabel("Team Dashboard")
        title.setStyleSheet(f"font-size: 24px; font-weight: 700; color: {TEXT};")
        self._subtitle = QLabel("Loading…")
        self._subtitle.setStyleSheet(f"font-size: 12px; color: {MUTED};")
        titles.addWidget(title)
        titles.addWidget(self._subtitle)
        head.addLayout(titles)
        head.addStretch()
        self._server_pill = _Pill()
        self._server_pill.set_state("Server: checking…", MUTED)
        self._queue_pill = _Pill()
        self._queue_pill.set_state("Uploads: —", MUTED)
        head.addWidget(self._server_pill)
        head.addWidget(self._queue_pill)
        refresh = QPushButton("↻  Refresh")
        refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh.setStyleSheet(
            f"QPushButton {{ background: {PANEL}; border: 1px solid {BORDER}; color: {TEXT}; "
            f"border-radius: 6px; padding: 6px 14px; font-size: 12px; }}"
            f"QPushButton:hover {{ background: {PANEL_ALT}; border-color: {BLUE}; }}"
        )
        refresh.clicked.connect(lambda: (self.refresh(force=True), self._check_connection()))
        head.addWidget(refresh)
        lay.addLayout(head)

        # Unlinked-teammate hint
        self._unlinked = QLabel("")
        self._unlinked.setWordWrap(True)
        self._unlinked.setStyleSheet(
            f"background: #2a2314; color: {AMBER}; border: 1px solid #4a3b1a; "
            f"border-radius: 8px; padding: 9px 12px; font-size: 12px;"
        )
        self._unlinked.hide()
        lay.addWidget(self._unlinked)

        # KPI cards
        cards = QGridLayout()
        cards.setSpacing(12)
        self._c_record = _Card("Record", GREEN)
        self._c_winrate = _Card("Match win rate", GREEN)
        self._c_rounds = _Card("Round win rate", PURPLE)
        self._c_atk = _Card("Attack", BLUE)
        self._c_def = _Card("Defense", ORANGE)
        self._c_streak = _Card("Current streak", RED)
        for i, c in enumerate((self._c_record, self._c_winrate, self._c_rounds,
                               self._c_atk, self._c_def, self._c_streak)):
            cards.addWidget(c, i // 3, i % 3)
        lay.addLayout(cards)

        # Form
        form_row = QHBoxLayout()
        form_row.addWidget(self._section("Last 10 matches"))
        form_row.addSpacing(12)
        self._form = _FormStrip()
        form_row.addWidget(self._form)
        form_row.addStretch()
        lay.addLayout(form_row)

        # Trends — where recent form sits versus earlier matches
        trend_head = QHBoxLayout()
        trend_head.addWidget(self._section("Where the team is heading"))
        trend_head.addSpacing(12)
        self._trend_caption = QLabel("")
        self._trend_caption.setStyleSheet(f"color: {FAINT}; font-size: 11px;")
        trend_head.addWidget(self._trend_caption)
        trend_head.addStretch()
        lay.addLayout(trend_head)

        tcards = QGridLayout()
        tcards.setSpacing(12)
        self._t_win = _Card("Match win rate trend", GREEN)
        self._t_round = _Card("Round win rate trend", PURPLE)
        self._t_atk = _Card("Attack trend", BLUE)
        self._t_def = _Card("Defense trend", ORANGE)
        for i, c in enumerate((self._t_win, self._t_round, self._t_atk, self._t_def)):
            tcards.addWidget(c, 0, i)
        lay.addLayout(tcards)

        # Recent matches | Maps
        two = QHBoxLayout()
        two.setSpacing(16)
        self._recent = self._table(["Date", "Map", "Rounds", "ATK", "DEF", "Result"], stretch=1)
        self._maps = self._table(["Map", "Played", "W–L", "Win %", "ATK %", "DEF %"], stretch=0)
        two.addLayout(self._panel("Recent matches", self._recent), 3)
        two.addLayout(self._panel("Map performance", self._maps), 2)
        lay.addLayout(two)

        # Opponents — our record against each team we've faced
        self._opponents = self._table(
            ["Opponent", "Played", "W–L", "Win %", "Rounds", "Round %"], stretch=0)
        lay.addLayout(self._panel(
            "Record by opponent  ·  recurring scrim teams first", self._opponents))

        # Opponent scouting — prep sheet for a recurring opponent
        scout_head = QHBoxLayout()
        scout_head.addWidget(self._section("Opponent scouting"))
        scout_head.addSpacing(12)
        self._scout_combo = QComboBox()
        self._scout_combo.setMinimumWidth(220)
        self._scout_combo.setStyleSheet(
            f"QComboBox {{ background: {PANEL}; color: {TEXT}; border: 1px solid {BORDER}; "
            f"border-radius: 6px; padding: 4px 8px; }}"
        )
        self._scout_combo.currentIndexChanged.connect(self._render_scout)
        scout_head.addWidget(self._scout_combo)
        scout_head.addStretch()
        lay.addLayout(scout_head)

        self._scout_summary = QLabel("")
        self._scout_summary.setWordWrap(True)
        self._scout_summary.setStyleSheet(f"color: {TEXT}; font-size: 13px;")
        lay.addWidget(self._scout_summary)
        self._scout_ops = QLabel("")
        self._scout_ops.setWordWrap(True)
        self._scout_ops.setStyleSheet(f"color: {MUTED}; font-size: 12px;")
        lay.addWidget(self._scout_ops)

        scout_tables = QHBoxLayout()
        scout_tables.setSpacing(16)
        self._scout_maps = self._table(["Map", "Played", "W–L", "Round %"], stretch=0)
        self._scout_sites = self._table(["Bomb site", "They", "Rounds", "Our round %"], stretch=0)
        self._scout_fraggers = self._table(["Watch (handle)", "Top op", "K", "D", "K/D"], stretch=0)
        scout_tables.addLayout(self._panel("Maps vs them", self._scout_maps), 1)
        scout_tables.addLayout(self._panel("Sites they attack / defend", self._scout_sites), 1)
        scout_tables.addLayout(self._panel("Players to watch", self._scout_fraggers), 1)
        lay.addLayout(scout_tables)

        # Leaderboard
        self._board = self._table(["Player", "Matches", "Kills", "Deaths", "Assists", "K/D", "KOST",
                                   "Survival", "Shots/Kill", "Dmg/Shot", "Avg TPS"], stretch=0)
        lay.addLayout(self._panel("Player leaderboard  ·  linked teammates", self._board))

        # Player detail
        detail_head = QHBoxLayout()
        detail_head.addWidget(self._section("Player detail"))
        detail_head.addSpacing(12)
        self._player_combo = QComboBox()
        self._player_combo.setMinimumWidth(220)
        self._player_combo.setStyleSheet(
            f"QComboBox {{ background: {PANEL}; color: {TEXT}; border: 1px solid {BORDER}; "
            f"border-radius: 6px; padding: 4px 8px; }}"
        )
        self._player_combo.currentIndexChanged.connect(self._render_player)
        detail_head.addWidget(self._player_combo)
        detail_head.addStretch()
        lay.addLayout(detail_head)

        pcards = QGridLayout()
        pcards.setSpacing(12)
        self._p_matches = _Card("Matches", GREEN)
        self._p_tps = _Card("Avg TPS", PURPLE)
        self._p_trend = _Card("Recent trend", BLUE)
        self._p_consistency = _Card("Consistency", ORANGE)
        self._p_consistency.setToolTip(
            "Spread of this player's TPS across matches — lower means steadier performance."
        )
        for i, c in enumerate((self._p_matches, self._p_tps, self._p_trend, self._p_consistency)):
            pcards.addWidget(c, 0, i)
        lay.addLayout(pcards)
        self._spark = _Sparkline()
        lay.addWidget(self._spark)
        self._p_table = self._table(["Date", "Map", "Result", "K–D–A", "K/D", "Survival", "TPS"], stretch=1)
        lay.addWidget(self._p_table)
        self._p_more = QLabel("")
        self._p_more.setStyleSheet(f"color: {FAINT}; font-size: 11px;")
        lay.addWidget(self._p_more)

        # Coaching — a focus you set, and whether the number it targeted actually moved
        coach_head = QHBoxLayout()
        coach_head.addWidget(self._section("Coaching — did it move the number?"))
        coach_head.addSpacing(12)
        add_cue = QPushButton("➕  Add coaching note")
        add_cue.setCursor(Qt.CursorShape.PointingHandCursor)
        add_cue.setStyleSheet(
            f"QPushButton {{ background: {PANEL}; border: 1px solid {BORDER}; color: {TEXT}; "
            f"border-radius: 6px; padding: 5px 12px; font-size: 11px; }}"
            f"QPushButton:hover {{ background: {PANEL_ALT}; border-color: {BLUE}; }}"
        )
        add_cue.clicked.connect(self._add_coaching_cue)
        coach_head.addWidget(add_cue)
        coach_head.addStretch()
        lay.addLayout(coach_head)
        self._coaching = self._table(
            ["Date", "Player", "Focus", "Note", "Before → After", "Change"], stretch=3)
        lay.addWidget(self._coaching)

        # Operators
        ops = QHBoxLayout()
        ops.setSpacing(16)
        self._ops_atk = self._table(["Operator", "Rounds", "Won", "Win %"], stretch=0)
        self._ops_def = self._table(["Operator", "Rounds", "Won", "Win %"], stretch=0)
        ops.addLayout(self._panel("Attack picks  ·  your team", self._ops_atk), 1)
        ops.addLayout(self._panel("Defense picks  ·  your team", self._ops_def), 1)
        lay.addLayout(ops)

        lay.addStretch()
        scroll.setWidget(content)
        outer.addWidget(scroll)

    def _section(self, text: str) -> QLabel:
        lbl = QLabel(text.upper())
        lbl.setStyleSheet(f"color: {MUTED}; font-size: 11px; font-weight: 600; letter-spacing: 1px;")
        return lbl

    def _panel(self, title: str, table: QTableWidget) -> QVBoxLayout:
        v = QVBoxLayout()
        v.setSpacing(8)
        v.addWidget(self._section(title))
        v.addWidget(table)
        return v

    def _table(self, headers: list[str], stretch: int) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(30)
        t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        t.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        t.setShowGrid(False)
        t.setAlternatingRowColors(True)
        t.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        t.setItemDelegate(_RateBarDelegate(t))
        hh = t.horizontalHeader()
        for i in range(len(headers)):
            hh.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch if i == stretch
                                    else QHeaderView.ResizeMode.ResizeToContents)
        t.setStyleSheet(
            f"QTableWidget {{ background: {PANEL}; alternate-background-color: {PANEL_ALT}; "
            f"border: 1px solid {BORDER}; border-radius: 10px; color: {TEXT}; }}"
            f"QTableWidget::item {{ padding: 0 10px; border: none; }}"
            f"QHeaderView::section {{ background: {PANEL}; color: {MUTED}; padding: 8px 10px; "
            f"font-size: 10px; font-weight: 600; border: none; border-bottom: 1px solid {BORDER}; }}"
        )
        return t

    @staticmethod
    def _cell(text, color: str = TEXT, rate: Optional[float] = None,
              align=Qt.AlignmentFlag.AlignCenter, tip: str = "") -> QTableWidgetItem:
        it = QTableWidgetItem(str(text))
        it.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        it.setForeground(QColor(color))
        if rate is not None:
            it.setData(_RATE_ROLE, rate)
        if tip:
            it.setToolTip(tip)
        return it

    @staticmethod
    def _fit(t: QTableWidget, rows: int) -> None:
        """Show every row without an inner scrollbar; the page scrolls."""
        t.setRowCount(rows)
        h = t.horizontalHeader().height() + max(rows, 1) * t.verticalHeader().defaultSectionSize() + 4
        t.setFixedHeight(h)

    # ─────────────────────────────────────────────────────────────────────────
    # LOADING
    # ─────────────────────────────────────────────────────────────────────────

    def refresh(self, force: bool = True) -> None:
        if self._loading:
            return
        self._loading = True
        if not self._vm:
            self._subtitle.setText("Loading…")
        sig = self._signature

        def work() -> None:
            try:
                self._signals.data_ready.emit(_load_dashboard(force, sig))
            except Exception as e:  # shown in the header, never crashes the tab
                self._signals.data_failed.emit(str(e))

        threading.Thread(target=work, daemon=True, name="DashboardLoad").start()

    def _check_connection(self) -> None:
        if self._checking:
            return
        self._checking = True

        def work() -> None:
            try:
                self._signals.status_ready.emit(_load_connection_status())
            except Exception as e:
                self._signals.status_ready.emit({"configured": True, "online": False, "error": str(e), "queue": {}})

        threading.Thread(target=work, daemon=True, name="DashboardStatus").start()

    def _on_failed(self, msg: str) -> None:
        self._loading = False
        self._subtitle.setText(f"Could not load data: {msg}")

    def _on_status(self, st: dict) -> None:
        self._checking = False
        if not st.get("configured"):
            self._server_pill.set_state("Server: local mode", MUTED)
        elif st.get("online"):
            self._server_pill.set_state("Server online", GREEN)
            self._server_pill.setToolTip(f"Checked {datetime.now():%H:%M:%S}")
        else:
            self._server_pill.set_state("Server unreachable", RED)
            self._server_pill.setToolTip(str(st.get("error") or ""))
        q = st.get("queue") or {}
        pending = q.get("waiting", 0) + q.get("failed", 0)
        if pending:
            self._queue_pill.set_state(f"{pending} upload(s) waiting", AMBER)
            self._queue_pill.setToolTip(
                f"{q.get('waiting', 0)} queued, {q.get('failed', 0)} retrying. "
                f"They send on their own when the server is reachable."
            )
        elif q.get("uploaded"):
            self._queue_pill.set_state(f"All {q['uploaded']} uploads sent", GREEN)
            self._queue_pill.setToolTip("")
        else:
            self._queue_pill.set_state("No uploads yet", MUTED)
            self._queue_pill.setToolTip("")

    def _on_data(self, vm: dict) -> None:
        self._loading = False
        self._signature = vm.get("signature")
        if vm.get("unchanged"):
            return
        self._vm = vm
        self._render()

    # ─────────────────────────────────────────────────────────────────────────
    # RENDER
    # ─────────────────────────────────────────────────────────────────────────

    def _render(self) -> None:
        vm = self._vm
        if not vm.get("matches"):
            self._subtitle.setText("No matches recorded yet — they appear here after your first import.")
        else:
            last = vm["last_played"]
            self._subtitle.setText(
                f"{vm['matches']} matches  ·  last played {last:%b %d, %H:%M}  ·  updated {datetime.now():%H:%M:%S}"
            )

        names = [n for n, _ in vm.get("unlinked", [])]
        if names:
            listed = ", ".join(f"{n} ({c})" for n, c in vm["unlinked"][:4])
            self._unlinked.setText(
                f"⚠  Frequent players not linked to a teammate: {listed}.  Match counts in brackets — "
                f"link them in Settings › Players so their stats count in the leaderboard."
            )
            self._unlinked.show()
        else:
            self._unlinked.hide()

        d, w, l = vm.get("decided", 0), vm.get("wins", 0), vm.get("losses", 0)
        self._c_record.set(f"{w}–{l}" if d else "—", f"{d} of {vm.get('matches', 0)} matches decided")
        self._c_winrate.set(_pct(vm.get("win_rate")), "matches won", _rate_color(vm.get("win_rate")))
        rw, rt = vm.get("rounds_won", 0), vm.get("rounds_total", 0)
        rr = rw / rt if rt else None
        self._c_rounds.set(_pct(rr), f"{rw} of {rt} rounds", _rate_color(rr))
        for card, key in ((self._c_atk, "atk"), (self._c_def, "def")):
            won, tot = vm.get(key, (0, 0))
            rate = won / tot if tot else None
            card.set(_pct(rate), f"{won} of {tot} rounds won", _rate_color(rate))
        kind, n = vm.get("streak", (None, 0))
        self._c_streak.set(f"{'W' if kind == 'win' else 'L'}{n}" if kind else "—",
                           "wins in a row" if kind == "win" else "losses in a row" if kind else "",
                           GREEN if kind == "win" else RED if kind else TEXT)
        self._form.set_form(vm.get("form", []))
        self._render_trends(vm.get("trends"))

        self._render_recent(vm.get("recent", []))
        self._render_maps(vm.get("maps", []))
        self._render_opponents(vm.get("opponents", []))
        self._fill_scout_combo()
        self._render_board(vm.get("leaderboard", []))
        self._render_ops(self._ops_atk, vm.get("operators", {}).get("attack", [])[:10])
        self._render_ops(self._ops_def, vm.get("operators", {}).get("defense", [])[:10])
        self._fill_player_combo()
        self._render_coaching(vm.get("coaching", []))

    def _render_recent(self, rows: list[dict]) -> None:
        t = self._recent
        self._fit(t, len(rows))
        for i, r in enumerate(rows):
            res = r["result"]
            label = (res or "draw/unknown").upper()
            color = GREEN if res == "win" else RED if res == "loss" else MUTED
            tip = "Result worked out from the round scores (older import)." if r["derived"] else ""
            t.setItem(i, 0, self._cell(f"{r['date']:%b %d  %H:%M}", MUTED))
            t.setItem(i, 1, self._cell(r["map"], align=Qt.AlignmentFlag.AlignLeft))
            t.setItem(i, 2, self._cell(f"{r['rounds_won']}–{r['rounds_lost']}"))
            aw, at = r["atk"]
            dw, dt = r["def"]
            t.setItem(i, 3, self._cell(f"{aw}/{at}" if at else "—", BLUE))
            t.setItem(i, 4, self._cell(f"{dw}/{dt}" if dt else "—", ORANGE))
            t.setItem(i, 5, self._cell(label + (" *" if r["derived"] else ""), color, tip=tip))

    def _render_maps(self, rows: list[dict]) -> None:
        t = self._maps
        self._fit(t, len(rows))
        for i, m in enumerate(rows):
            t.setItem(i, 0, self._cell(m["map"], align=Qt.AlignmentFlag.AlignLeft))
            t.setItem(i, 1, self._cell(m["played"]))
            t.setItem(i, 2, self._cell(f"{m['wins']}–{m['losses']}", MUTED))
            t.setItem(i, 3, self._cell(_pct(m["win_rate"]), _rate_color(m["win_rate"]), m["win_rate"]))
            t.setItem(i, 4, self._cell(_pct(m["atk_rate"]), MUTED, m["atk_rate"]))
            t.setItem(i, 5, self._cell(_pct(m["def_rate"]), MUTED, m["def_rate"]))

    @staticmethod
    def _delta(earlier_rate: Optional[float], delta: Optional[float]) -> tuple[str, str]:
        """(sub-line, colour) for a trend card: direction + the earlier baseline."""
        if delta is None:
            return "no comparison yet", MUTED
        was = f"was {_pct(earlier_rate)}"
        if abs(delta) < 0.005:
            return f"holding steady  ·  {was}", MUTED
        arrow = "▲" if delta > 0 else "▼"
        return f"{arrow} {abs(delta):.0%}  ·  {was}", GREEN if delta > 0 else RED

    def _render_trends(self, tr: Optional[dict]) -> None:
        cards = (self._t_win, self._t_round, self._t_atk, self._t_def)
        if not tr:
            self._trend_caption.setText("appears after 6+ decided matches")
            for c in cards:
                c.set("—", "not enough matches yet", MUTED)
            return
        e, r = tr["earlier"], tr["recent"]
        self._trend_caption.setText(f"latest {r['matches']} matches vs the {e['matches']} before")
        specs = (
            (self._t_win, r["win_rate"], e["win_rate"], tr["delta_win"]),
            (self._t_round, r["round_rate"], e["round_rate"], tr["delta_round"]),
            (self._t_atk, r["atk_rate"], e["atk_rate"], tr["delta_atk"]),
            (self._t_def, r["def_rate"], e["def_rate"], tr["delta_def"]),
        )
        for card, recent_rate, earlier_rate, delta in specs:
            sub, color = self._delta(earlier_rate, delta)
            card.set(_pct(recent_rate), sub, color)

    def _render_opponents(self, rows: list[dict]) -> None:
        t = self._opponents
        self._fit(t, len(rows))
        for i, o in enumerate(rows):
            rtot = o["rounds_won"] + o["rounds_lost"]
            rrate = o["rounds_won"] / rtot if rtot else None
            unknown = o["opponent"] == "—"
            label = "Imported / unknown" if unknown else o["opponent"]
            t.setItem(i, 0, self._cell(label, MUTED if unknown else TEXT,
                                       align=Qt.AlignmentFlag.AlignLeft))
            t.setItem(i, 1, self._cell(o["played"]))
            t.setItem(i, 2, self._cell(f"{o['wins']}–{o['losses']}", MUTED))
            t.setItem(i, 3, self._cell(_pct(o["win_rate"]), _rate_color(o["win_rate"]), o["win_rate"]))
            t.setItem(i, 4, self._cell(f"{o['rounds_won']}–{o['rounds_lost']}", MUTED))
            t.setItem(i, 5, self._cell(_pct(rrate), MUTED, rrate))

    # ── Opponent scouting ──────────────────────────────────────────────────

    def _fill_scout_combo(self) -> None:
        scouts = self._vm.get("opponent_scout", {}) or {}
        order = sorted(scouts.values(), key=lambda s: (-s.get("played", 0), s.get("opponent", "")))
        combo = self._scout_combo
        prev = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for s in order:
            combo.addItem(f"{s['opponent']}  ({s['played']} games)", s["opponent"])
        if combo.count() == 0:
            combo.addItem("No recurring opponent yet", None)
        idx = combo.findData(prev) if prev is not None else -1
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)
        self._render_scout()

    def _render_scout(self, *_args) -> None:
        name = self._scout_combo.currentData()
        s = (self._vm.get("opponent_scout", {}) or {}).get(name) if name else None
        if not s:
            self._scout_summary.setText("Play a team twice and their scouting sheet appears here.")
            self._scout_ops.setText("")
            for t in (self._scout_maps, self._scout_sites, self._scout_fraggers):
                self._fit(t, 0)
            return

        a, d = s.get("our_atk_rate"), s.get("our_def_rate")
        if a is None or d is None or abs(a - d) < 0.08:
            hint = "fairly balanced across sides"
        else:
            # our weaker side => the side they're stronger on
            hint = "tougher for us on their defense" if a < d else "tougher for us on their attack"
        self._scout_summary.setText(
            f"<b>{s['opponent']}</b> — we're {s['wins']}–{s['losses']} ({s['rounds_won']}–{s['rounds_lost']} rounds).  "
            f"Our attack {_pct(a)}, our defense {_pct(d)}  "
            f"<span style='color:{FAINT}'>({hint})</span>."
        )
        atk = ", ".join(f"{o['operator']} ×{o['rounds']}" for o in s.get("their_attack_ops", [])) or "—"
        dfn = ", ".join(f"{o['operator']} ×{o['rounds']}" for o in s.get("their_defense_ops", [])) or "—"
        self._scout_ops.setText(f"Their picks —  ATK: {atk}    ·    DEF: {dfn}")

        maps = s.get("maps", [])
        self._fit(self._scout_maps, len(maps))
        for i, mrow in enumerate(maps):
            self._scout_maps.setItem(i, 0, self._cell(mrow["map"], align=Qt.AlignmentFlag.AlignLeft))
            self._scout_maps.setItem(i, 1, self._cell(mrow["played"]))
            self._scout_maps.setItem(i, 2, self._cell(f"{mrow['wins']}–{mrow['losses']}", MUTED))
            self._scout_maps.setItem(i, 3, self._cell(_pct(mrow["round_rate"]), MUTED, mrow["round_rate"]))

        sites = ([("ATK", r) for r in s.get("sites_they_attack", [])]
                 + [("DEF", r) for r in s.get("sites_they_defend", [])])
        self._fit(self._scout_sites, len(sites))
        for i, (kind, r) in enumerate(sites):
            self._scout_sites.setItem(i, 0, self._cell(r["site"], align=Qt.AlignmentFlag.AlignLeft))
            self._scout_sites.setItem(i, 1, self._cell(kind, BLUE if kind == "ATK" else ORANGE))
            self._scout_sites.setItem(i, 2, self._cell(r["rounds"]))
            self._scout_sites.setItem(i, 3, self._cell(_pct(r["our_round_rate"]), MUTED, r["our_round_rate"]))

        fr = s.get("fraggers", [])
        self._fit(self._scout_fraggers, len(fr))
        for i, f in enumerate(fr):
            self._scout_fraggers.setItem(i, 0, self._cell(f["handle"], align=Qt.AlignmentFlag.AlignLeft))
            self._scout_fraggers.setItem(i, 1, self._cell(f.get("top_operator") or "—", MUTED))
            self._scout_fraggers.setItem(i, 2, self._cell(f["kills"]))
            self._scout_fraggers.setItem(i, 3, self._cell(f["deaths"], MUTED))
            self._scout_fraggers.setItem(i, 4, self._cell(f"{f['kd']:.2f}", GREEN if f["kd"] >= 1 else RED))

    # ── Coaching ───────────────────────────────────────────────────────────

    @staticmethod
    def _fmt_metric(metric: str, v) -> str:
        if v is None:
            return "—"
        return f"{v:.0%}" if metric in ("survival", "kost") else f"{v:.2f}"

    def _render_coaching(self, cues: list[dict]) -> None:
        t = self._coaching
        self._fit(t, len(cues))
        for i, c in enumerate(cues):
            metric = c.get("metric", "")
            lift = c.get("lift") or {}
            t.setItem(i, 0, self._cell(c.get("date", ""), MUTED, align=Qt.AlignmentFlag.AlignLeft))
            t.setItem(i, 1, self._cell(c.get("player", ""), align=Qt.AlignmentFlag.AlignLeft))
            t.setItem(i, 2, self._cell(c.get("metric_label", ""), align=Qt.AlignmentFlag.AlignLeft))
            t.setItem(i, 3, self._cell(c.get("note", ""), align=Qt.AlignmentFlag.AlignLeft))
            b, a = lift.get("before"), lift.get("after")
            if b is not None and a is not None:
                ba = (f"{self._fmt_metric(metric, b)} → {self._fmt_metric(metric, a)}  "
                      f"({lift.get('n_before')}→{lift.get('n_after')})")
            else:
                ba = f"not enough matches yet ({lift.get('n_before', 0)} before, {lift.get('n_after', 0)} after)"
            t.setItem(i, 4, self._cell(ba, MUTED, align=Qt.AlignmentFlag.AlignLeft))
            delta = lift.get("delta")
            if delta is None:
                t.setItem(i, 5, self._cell("—", MUTED))
            else:
                arrow = "▲" if delta > 0 else "▼" if delta < 0 else "–"
                color = (GREEN if delta > 0 else RED if delta < 0 else MUTED) if lift.get("meaningful") else FAINT
                suffix = "" if lift.get("meaningful") else "  (thin)"
                t.setItem(i, 5, self._cell(f"{arrow} {self._fmt_metric(metric, abs(delta)).lstrip('+')}{suffix}", color))

    def _add_coaching_cue(self) -> None:
        from PySide6.QtWidgets import (QComboBox as _C, QDialog, QDialogButtonBox, QFormLayout,
                                       QLineEdit, QMessageBox)
        from analysis.coaching import METRICS, METRIC_LABEL, add_cue

        roster = self._vm.get("roster", [])
        if not roster:
            QMessageBox.information(self, "No players", "Link your teammates in Settings first.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Add coaching note")
        dlg.setMinimumWidth(360)
        form = QFormLayout(dlg)
        player = _C()
        for _pid, name in roster:
            player.addItem(name, name)
        metric = _C()
        for m in METRICS:
            metric.addItem(METRIC_LABEL[m], m)
        when = QLineEdit(datetime.now().strftime("%Y-%m-%d"))
        note = QLineEdit()
        note.setPlaceholderText("e.g. get into site faster")
        form.addRow("Player:", player)
        form.addRow("Focus:", metric)
        form.addRow("Date given:", when)
        form.addRow("Note:", note)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        add_cue(player.currentData(), metric.currentData(), note.text().strip(),
                when=when.text().strip() or None)
        self.refresh(force=True)

    def _render_board(self, rows: list[dict]) -> None:
        t = self._board
        self._fit(t, len(rows))
        for i, p in enumerate(rows):
            t.setItem(i, 0, self._cell(p["name"], align=Qt.AlignmentFlag.AlignLeft))
            t.setItem(i, 1, self._cell(p["matches"]))
            t.setItem(i, 2, self._cell(p["kills"]))
            t.setItem(i, 3, self._cell(p["deaths"]))
            t.setItem(i, 4, self._cell(p["assists"], BLUE))
            t.setItem(i, 5, self._cell(f"{p['kd']:.2f}", GREEN if p["kd"] >= 1 else RED))
            kost = p.get("kost")
            t.setItem(i, 6, self._cell(_pct(kost), _rate_color(kost), kost))
            t.setItem(i, 7, self._cell(_pct(p["survival"]), MUTED, p["survival"]))
            # Both sides since the loadout chain (2026-12-10); a dash means "not measured",
            # never "didn't shoot".
            spk = p.get("spk")
            tip = ("Shots fired per kill, from the replay's ammo stream, attack and defence. "
                   "A dash means not measured, not that they didn't shoot."
                   + (f"\n{p['shots']} shots counted." if p.get("shots") else ""))
            t.setItem(i, 8, self._cell("—" if spk is None else f"{spk:.1f}", MUTED, spk, tip=tip))
            dps = p.get("dps")
            tip = ("Damage dealt to players per shot fired, from the replay's health stream, each "
                   "hit credited to the enemy who was firing. It measures how often shots land. "
                   "Shots at drones, gadgets and walls count as shots with no damage, so compare "
                   "players on similar roles. A dash means too few measured shots.")
            t.setItem(i, 9, self._cell("—" if dps is None else f"{dps:.2f}", MUTED, dps, tip=tip))
            t.setItem(i, 10, self._cell(f"{p['tps']:.3f}", PURPLE))

    def _render_ops(self, t: QTableWidget, rows: list[dict]) -> None:
        self._fit(t, len(rows))
        for i, o in enumerate(rows):
            t.setItem(i, 0, self._cell(o["operator"], align=Qt.AlignmentFlag.AlignLeft))
            t.setItem(i, 1, self._cell(o["rounds"]))
            t.setItem(i, 2, self._cell(o["wins"], MUTED))
            t.setItem(i, 3, self._cell(_pct(o["win_rate"]), _rate_color(o["win_rate"]), o["win_rate"]))

    # ── Player detail ────────────────────────────────────────────────────────

    def _fill_player_combo(self) -> None:
        detail = self._vm.get("player_detail", {})
        roster = sorted(self._vm.get("roster", []),
                        key=lambda p: (-len(detail.get(p[0], {}).get("rows", [])), p[1].lower()))
        combo = self._player_combo
        prev = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        for pid, name in roster:
            n = len(detail.get(pid, {}).get("rows", []))
            combo.addItem(f"{name}  ({n} match{'es' if n != 1 else ''})" if n else f"{name}  (no matches yet)", pid)
        idx = combo.findData(prev) if prev is not None else -1
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)
        self._render_player()

    def _render_player(self, *_args) -> None:
        pid = self._player_combo.currentData()
        info = self._vm.get("player_detail", {}).get(pid) if pid is not None else None
        rows = info["rows"] if info else []
        self._spark.set_rows(rows)
        t = self._p_table
        shown = list(reversed(rows))[:self.PLAYER_ROWS]
        self._fit(t, len(shown))
        self._p_more.setText(
            f"Showing the latest {len(shown)} of {len(rows)} matches — the chart above covers all of them."
            if len(rows) > len(shown) else ""
        )
        for i, r in enumerate(shown):
            t.setItem(i, 0, self._cell(f"{r['date']:%b %d  %H:%M}", MUTED))
            t.setItem(i, 1, self._cell(r["map"], align=Qt.AlignmentFlag.AlignLeft))
            t.setItem(i, 2, self._cell(r["result"].upper(), GREEN if r["result"] == "win" else RED))
            t.setItem(i, 3, self._cell(f"{r['k']}–{r['d']}–{r['a']}"))
            t.setItem(i, 4, self._cell(f"{r['kd']:.2f}", GREEN if r["kd"] >= 1 else RED))
            t.setItem(i, 5, self._cell(_pct(r["survival"]), MUTED, r["survival"]))
            t.setItem(i, 6, self._cell(f"{r['tps']:.3f}", PURPLE))

        if not rows:
            for c in (self._p_matches, self._p_tps, self._p_trend, self._p_consistency):
                c.set("—", "")
            if pid is not None:
                self._p_matches.set("0", "no linked stats yet")
            return
        wins = sum(1 for r in rows if r["result"] == "win")
        self._p_matches.set(str(len(rows)), f"{wins}–{len(rows) - wins} in those matches")
        self._p_tps.set(f"{info['avg_tps']:.3f}", "tactical performance score", PURPLE)
        tr = info["trend"]
        if tr is None:
            self._p_trend.set("—", "needs 4+ matches", MUTED)
        elif abs(tr) < 0.01:
            self._p_trend.set("Flat", "recent third vs earlier", MUTED)
        else:
            self._p_trend.set(f"{'▲' if tr > 0 else '▼'} {abs(tr):.3f}", "recent third vs earlier",
                              GREEN if tr > 0 else RED)
        cs = info["consistency"]
        if cs is None:
            self._p_consistency.set("—", "needs 2+ matches", MUTED)
        else:
            self._p_consistency.set(f"{cs:.3f}", "lower is steadier",
                                    GREEN if cs < 0.05 else AMBER if cs < 0.12 else RED)
