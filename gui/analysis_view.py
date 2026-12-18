from pathlib import Path

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
    QPushButton, QTableWidget, QTableWidgetItem, QMessageBox,
    QHeaderView, QTabWidget, QTextEdit, QSplitter, QInputDialog,
    QDialog, QDialogButtonBox, QFormLayout, QLineEdit,
    QScrollArea, QFrame, QApplication, QCheckBox
)
from PySide6.QtCore import Qt

from app.app_controller import AppController


class AnalysisView(QWidget):
    def __init__(self, parent, controller: AppController):
        super().__init__(parent)
        self.controller = controller
        self._build_layout()
        self.load_matches()

    def _build_layout(self) -> None:
        # Wrapped in a QScrollArea (same pattern as dashboard_view.py): the
        # inner _tabs' own tables/text areas already scroll internally, but
        # the outer page (header + selector row + summary bar + tabs) had
        # no fallback if it ever needed more vertical room than a short
        # screen has to give.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        # ── Header ────────────────────────────────────────────
        header = QLabel("Match Analysis")
        header.setStyleSheet("font-size: 24px; font-weight: bold;")
        header.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(header)

        # ── Match selector row ────────────────────────────────
        selection_layout = QHBoxLayout()
        selection_layout.addWidget(QLabel("Select Match:"))

        self.match_dropdown = QComboBox()
        self.match_dropdown.setMinimumWidth(300)
        self.match_dropdown.currentIndexChanged.connect(self._on_match_changed)
        selection_layout.addWidget(self.match_dropdown, stretch=1)

        rename_btn = QPushButton("✏  Rename")
        rename_btn.setToolTip("Set opponent name and map for this match")
        rename_btn.clicked.connect(self._rename_match)
        selection_layout.addWidget(rename_btn)

        run_btn = QPushButton("▶  Run Analysis")
        run_btn.clicked.connect(self.run_analysis)
        self._run_btn = run_btn
        selection_layout.addWidget(self._run_btn)

        report_btn = QPushButton("📄  Generate Report")
        report_btn.clicked.connect(self.generate_report)
        selection_layout.addWidget(report_btn)

        tag_speakers_btn = QPushButton("🗣  Tag Speakers")
        tag_speakers_btn.setToolTip(
            "Assign real player names to this match's diarized comms speakers"
        )
        tag_speakers_btn.clicked.connect(self._tag_speakers)
        selection_layout.addWidget(tag_speakers_btn)

        layout.addLayout(selection_layout)

        # ── Match summary bar ─────────────────────────────────
        self._summary_label = QLabel("")
        self._summary_label.setStyleSheet(
            "font-size: 13px; color: #aaa; padding: 4px 0;"
        )
        layout.addWidget(self._summary_label)

        # ── Tabs ──────────────────────────────────────────────
        self._tabs = QTabWidget()

        # Tab 1: Metrics
        metrics_widget = QWidget()
        metrics_layout = QVBoxLayout(metrics_widget)
        metrics_layout.setContentsMargins(0, 8, 0, 0)
        self.results_table = QTableWidget(0, 2)
        self.results_table.setHorizontalHeaderLabels(["Metric", "Value"])
        self.results_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.results_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.results_table.setAlternatingRowColors(True)
        self.results_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.results_table.verticalHeader().setVisible(False)
        metrics_layout.addWidget(self.results_table)
        self._tabs.addTab(metrics_widget, "📊 Metrics")

        # Tab 2: AI Intel
        intel_widget = QWidget()
        intel_layout = QVBoxLayout(intel_widget)
        intel_layout.setContentsMargins(0, 8, 0, 0)

        self._intel_match_label = QLabel("Match Summary")
        self._intel_match_label.setStyleSheet("font-weight: bold; font-size: 13px;")
        intel_layout.addWidget(self._intel_match_label)

        self._intel_match_text = QTextEdit()
        self._intel_match_text.setReadOnly(True)
        self._intel_match_text.setPlaceholderText("Run Analysis to generate AI tactical summary...")
        self._intel_match_text.setMaximumHeight(200)
        intel_layout.addWidget(self._intel_match_text)

        self._intel_player_label = QLabel("Player Intel")
        self._intel_player_label.setStyleSheet("font-weight: bold; font-size: 13px; margin-top: 8px;")
        intel_layout.addWidget(self._intel_player_label)

        self._intel_player_table = QTableWidget(0, 2)
        self._intel_player_table.setHorizontalHeaderLabels(["Player", "AI Feedback"])
        self._intel_player_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self._intel_player_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._intel_player_table.setAlternatingRowColors(True)
        self._intel_player_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._intel_player_table.verticalHeader().setVisible(False)
        self._intel_player_table.setWordWrap(True)
        intel_layout.addWidget(self._intel_player_table)
        self._tabs.addTab(intel_widget, "🤖 AI Intel")

        # Tab 3: Rounds breakdown
        rounds_widget = QWidget()
        rounds_layout = QVBoxLayout(rounds_widget)
        rounds_layout.setContentsMargins(0, 8, 0, 0)
        self._rounds_table = QTableWidget(0, 5)
        self._rounds_table.setHorizontalHeaderLabels(["Round", "Side", "Site", "Outcome", "Team K/D"])
        for col in range(5):
            self._rounds_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        self._rounds_table.setAlternatingRowColors(True)
        self._rounds_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._rounds_table.verticalHeader().setVisible(False)
        self._rounds_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._rounds_table.cellDoubleClicked.connect(lambda row, _col: self._watch_round(row))
        replay_row = QHBoxLayout()
        self._replay_btn = QPushButton("▶  Watch round replay")
        self._replay_btn.setToolTip("Every player moving through the chosen round, on the floor plan, in your browser. "
                                    "Double-clicking a round does the same.")
        self._replay_btn.clicked.connect(lambda: self._watch_round(self._rounds_table.currentRow()))
        replay_row.addWidget(self._replay_btn)
        replay_row.addStretch()
        rounds_layout.addLayout(replay_row)
        rounds_layout.addWidget(self._rounds_table)
        self._tabs.addTab(rounds_widget, "📋 Rounds")

        # Tab 4: Data Inspector ── NEW
        inspector_widget = self._build_inspector_tab()
        self._tabs.addTab(inspector_widget, "🔍 Data Inspector")

        # Tab 5: Film Room — jump into the game VOD at each round / death
        self._tabs.addTab(self._build_film_room_tab(), "🎬 Film Room")

        # Tab 6: the host's sensitivity and settings on each PC
        from gui.sensitivity_view import SensitivityView
        self.sensitivity_view = SensitivityView()
        self._tabs.addTab(self.sensitivity_view, "🎯 Aim && Settings")

        layout.addWidget(self._tabs)

        scroll.setWidget(content)
        outer.addWidget(scroll)

    # =====================================================
    # FILM ROOM TAB  (jump into the game VOD at each moment)
    # =====================================================

    def _build_film_room_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)

        info = QLabel(
            "Jump into your POV recording at the moment the data flags — round starts, every death on "
            "the team, your kills, plants. Needs this match's game VOD in the recordings folder. Install "
            "VLC or mpv for one-click seeking; otherwise the video opens and the time is copied to scrub to. "
            "A ~ marks an estimated time (this match predates per-round timestamps — the in-game clock helps)."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #888; font-size: 11px;")
        layout.addWidget(info)

        recover_row = QHBoxLayout()
        self._recover_btn = QPushButton("🎞  Recover match from VOD (AI)")
        self._recover_btn.setToolTip(
            "When a replay is gone, read the final scoreboard out of the VOD with the local vision model.\n"
            "Slow (a few minutes on CPU). Set the vision model in Settings → AI/Models first."
        )
        self._recover_btn.clicked.connect(self._recover_from_vod)
        recover_row.addWidget(self._recover_btn)
        recover_row.addSpacing(16)
        self._film_allkills = QCheckBox("Full kill feed (both teams)")
        self._film_allkills.setToolTip("Show every kill in the match from the replay, not just your team's.")
        self._film_allkills.stateChanged.connect(
            lambda: self._load_film_room(self.match_dropdown.currentData()))
        recover_row.addWidget(self._film_allkills)
        recover_row.addStretch()
        layout.addLayout(recover_row)

        self._film_status = QLabel("")
        self._film_status.setWordWrap(True)
        self._film_status.setStyleSheet("color: #aaa; font-size: 11px; padding: 2px 0;")
        layout.addWidget(self._film_status)

        self._film_table = QTableWidget(0, 5)
        self._film_table.setHorizontalHeaderLabels(["Round", "Clock", "Moment", "VOD time", ""])
        hh = self._film_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self._film_table.setAlternatingRowColors(True)
        self._film_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._film_table.verticalHeader().setVisible(False)
        layout.addWidget(self._film_table)
        self._film_vod_dir = None
        return w

    _KIND_LABEL = {"round": "▸ Round", "your_death": "✖ Death", "your_kill": "◎ Kill",
                   "kill": "• Kill", "plant": "⬣ Plant", "defuse": "⬣ Defuse"}
    _KIND_COLOR = {"your_death": Qt.GlobalColor.red, "your_kill": Qt.GlobalColor.green,
                   "kill": Qt.GlobalColor.gray, "plant": Qt.GlobalColor.darkYellow,
                   "defuse": Qt.GlobalColor.darkYellow}

    def _load_film_room(self, match_id, repo=None, recordings_dir=None) -> None:
        tbl = self._film_table
        tbl.setRowCount(0)
        self._film_status.setText("")
        if match_id is None:
            return
        try:
            from analysis.vod_index import build_vod_index
            if repo is None:
                from database.repositories import Repository
                repo = Repository()
            if recordings_dir is None:
                from app.config import RECORDINGS_DIR
                recordings_dir = RECORDINGS_DIR

            match = repo.get_match_full(match_id)
            if match is None:
                return
            events = self._load_round_events(repo, match_id)
            round_times = self._load_round_times(repo, match_id)
            ours, display = self._resolve_film_ours(repo, match_id, match, events)
            name_of = self._film_name_resolver(match, ours or set(), display)

            self._film_vod_dir = str(recordings_dir)
            idx = build_vod_index(match, round_times, Path(recordings_dir),
                                  events=events, ours=ours, display=display, name_of=name_of,
                                  all_kills=self._film_allkills.isChecked())
            if not idx["found"]:
                self._film_status.setText(
                    f"No game VOD for this match: {idx['reason']}. Record your gameplay (R6_Game scene) "
                    "and keep it in the recordings folder to use the Film Room."
                )
                return

            vids = ", ".join(idx["video"]) or "—"
            note = "   ·   ~ = estimated time" if idx["approx_any"] else ""
            self._film_status.setText(f"VOD: {vids}{note}")

            for mo in idx["moments"]:
                row = tbl.rowCount()
                tbl.insertRow(row)
                tbl.setItem(row, 0, QTableWidgetItem(f"R{mo['round']}"))
                tbl.setItem(row, 1, QTableWidgetItem(mo.get("clock") or ""))
                kind_label = self._KIND_LABEL.get(mo["kind"], mo["kind"])
                moment_item = QTableWidgetItem(f"{kind_label}  {mo['label']}")
                color = self._KIND_COLOR.get(mo["kind"])
                if color is not None:
                    moment_item.setForeground(color)
                tbl.setItem(row, 2, moment_item)
                vod_text = ("~ " if mo["approx"] else "") + mo["offset_hms"]
                tbl.setItem(row, 3, QTableWidgetItem(vod_text))

                btn = QPushButton("▶ Watch")
                btn.setMaximumWidth(90)
                btn.clicked.connect(self._film_watcher(mo["file"], mo["offset_sec"]))
                tbl.setCellWidget(row, 4, btn)
        except Exception as e:
            self._film_status.setText(f"Film Room error: {e}")

    def _film_watcher(self, file_name: str, offset_sec: float):
        """A fresh click handler per row (closure over this row's file + offset)."""
        def _go():
            self._watch_moment(file_name, offset_sec)
        return _go

    def _watch_moment(self, file_name: str, offset_sec: float) -> None:
        from integration.vod_player import open_vod_at
        if not self._film_vod_dir:
            return
        res = open_vod_at(Path(self._film_vod_dir), file_name, offset_sec)
        if not res["opened"]:
            self._film_status.setText(f"Couldn't open the VOD: {res.get('error')}")
            return
        name = Path(res["path"]).name if res.get("path") else file_name
        if res["seeked"]:
            self._film_status.setText(f"▶ {name} at {res['offset_hms']} ({res['player']}).")
        else:
            try:
                QApplication.clipboard().setText(res["offset_hms"])
                copied = " (copied)"
            except Exception:
                copied = ""
            self._film_status.setText(
                f"▶ Opened {name} — scrub to {res['offset_hms']}{copied}. Install VLC/mpv for auto-seek."
            )

    def _recover_from_vod(self) -> None:
        match_id = self.match_dropdown.currentData()
        if match_id is None:
            QMessageBox.warning(self, "No match", "Select a match first.")
            return
        from integration.vod_vision import reconstruct_settings
        model, url = reconstruct_settings()
        if not model:
            QMessageBox.information(
                self, "Vision model not set",
                "Set a vision model in Settings → AI/Models (e.g. qwen2.5vl:7b) first — it reads the match "
                "scoreboard out of the VOD when the replay is gone.")
            return
        if QMessageBox.question(
                self, "Recover from VOD",
                "Read this match's scoreboard out of the VOD with the local vision model?\n\n"
                "This is slow — a few minutes on CPU — and runs in the background.") \
                != QMessageBox.StandardButton.Yes:
            return

        self._recover_btn.setEnabled(False)
        self._recover_btn.setText("🎞  Recovering…  (a few minutes)")
        self._film_status.setText("Starting the vision model and reading frames from the VOD…")

        from PySide6.QtCore import QThread, QObject, Signal as QSignal
        from app.config import RECORDINGS_DIR

        class _Worker(QObject):
            done = QSignal(dict)
            failed = QSignal(str)

            def __init__(self, view, mid, model, url):
                super().__init__()
                self._v, self._mid, self._model, self._url = view, mid, model, url

            def run(self):
                try:
                    from database.repositories import Repository
                    from integration.vod_vision import ensure_vision_ollama, recover_match_from_vod
                    repo = Repository()
                    match = repo.get_match_full(self._mid)
                    if match is None:
                        self.failed.emit("Match not found.")
                        return
                    events = self._v._load_round_events(repo, self._mid)
                    round_times = self._v._load_round_times(repo, self._mid)
                    use_url, reason = ensure_vision_ollama(self._model, self._url)
                    if not use_url:
                        self.failed.emit(f"vision model unavailable — {reason}")
                        return
                    res = recover_match_from_vod(match, round_times, RECORDINGS_DIR, self._model,
                                                 ollama_url=use_url, events=events)
                    self.done.emit(res)
                except Exception as e:
                    self.failed.emit(str(e))

        self._recover_thread = QThread()
        self._recover_worker = _Worker(self, match_id, model, url)
        self._recover_worker.moveToThread(self._recover_thread)
        self._recover_thread.started.connect(self._recover_worker.run)
        self._recover_worker.done.connect(self._on_recover_done)
        self._recover_worker.failed.connect(self._on_recover_failed)
        self._recover_worker.done.connect(self._recover_thread.quit)
        self._recover_worker.failed.connect(self._recover_thread.quit)
        self._recover_thread.finished.connect(self._recover_thread.deleteLater)
        self._recover_thread.start()

    def _reset_recover_btn(self) -> None:
        self._recover_btn.setEnabled(True)
        self._recover_btn.setText("🎞  Recover match from VOD (AI)")

    def _on_recover_failed(self, msg: str) -> None:
        self._reset_recover_btn()
        self._film_status.setText(f"Recovery failed: {msg}")

    def _on_recover_done(self, res: dict) -> None:
        self._reset_recover_btn()
        if not res.get("found"):
            self._film_status.setText(
                f"Couldn't recover a scoreboard: {res.get('reason')}  "
                f"(read {res.get('frames_recognised', 0)}/{res.get('frames_tried', 0)} frames)")
            return
        rec = res["record"]
        self._film_status.setText(
            f"Recovered from {res.get('vod')} — {res.get('frames_recognised')} scoreboard frame(s), "
            f"confidence {rec.get('confidence')}.")
        lines = [f"Final score:  {rec.get('our_score')} – {rec.get('their_score')}", ""]
        for p in rec.get("players", []):
            lines.append(f"  {str(p.get('name', '')):<18} {p.get('kills', 0)}-{p.get('deaths', 0)}   "
                         f"{p.get('operator', '') or ''}")
        lines += ["", "This is a read from the video, not the replay — check it before trusting the numbers."]
        QMessageBox.information(self, "Recovered scoreboard (from VOD)", "\n".join(lines))

    def _load_round_events(self, repo, match_id: int) -> dict:
        import json
        out: dict[int, dict] = {}
        try:
            with repo.db.get_connection() as conn:
                rows = conn.execute(
                    """SELECT metric_name, metric_text FROM derived_metrics
                       WHERE match_id = ? AND metric_name LIKE 'round_%_events'
                         AND metric_text IS NOT NULL""",
                    (match_id,),
                ).fetchall()
            for r in rows:
                try:
                    n = int(str(r["metric_name"]).split("_")[1])
                    out[n] = json.loads(r["metric_text"])
                except (ValueError, IndexError, TypeError):
                    continue
        except Exception:
            pass
        return out

    def _load_round_times(self, repo, match_id: int) -> dict:
        import json
        try:
            with repo.db.get_connection() as conn:
                row = conn.execute(
                    "SELECT metric_text FROM derived_metrics WHERE match_id = ? AND metric_name = 'round_times'",
                    (match_id,),
                ).fetchone()
            if row and row[0]:
                return {int(k): v for k, v in json.loads(row[0]).items()}
        except Exception:
            pass
        return {}

    def _film_name_resolver(self, match, ours: set, display: dict):
        """How a player is shown in the Film Room: enemies by OPERATOR only (we read their handle from the
        replay but show the operator, per the naming convention); teammates as 'operator - username' so it's
        clear who AND what they were on. Operators are per round, so this is keyed by (round, player)."""
        def _n(s):
            return str(s or "").strip().lower()

        # (round, resolved-player-name) -> operator, from the stored player stats (both teams).
        op_by: dict = {}
        for r in getattr(match, "rounds", []) or []:
            rn = int(getattr(r, "round_number", 0))
            for ps in getattr(r, "player_stats", None) or []:
                nm = _n(getattr(getattr(ps, "player", None), "name", None))
                op = getattr(getattr(ps, "operator", None), "name", None)
                if nm and op:
                    op_by[(rn, nm)] = op

        def name_of(round_number, raw_username):
            nu = _n(raw_username)
            if nu in ours:
                # teammate: their stats are under their canonical name, so map the raw handle across first
                canon = display.get(nu, raw_username)
                op = op_by.get((int(round_number), _n(canon)))
                return f"{op} - {raw_username}" if op else str(raw_username)
            op = op_by.get((int(round_number), nu))
            return op or str(raw_username)      # enemy: operator only (handle only if the op is unknown)

        return name_of

    def _resolve_film_ours(self, repo, match_id: int, match, events: dict):
        """(ours, display): normalized usernames on our team, and username->shown-name for them. From the
        stored our_players metric where present, then by resolving every event username to a team member,
        so the Film Room still filters correctly on matches that never had AI analysis run."""
        import json
        ours: set[str] = set()
        display: dict[str, str] = {}

        try:
            with repo.db.get_connection() as conn:
                row = conn.execute(
                    "SELECT metric_text FROM derived_metrics WHERE match_id = ? AND metric_name = 'our_players'",
                    (match_id,),
                ).fetchone()
            if row and row[0]:
                for u in json.loads(row[0]):
                    ours.add(str(u).strip().lower())
        except Exception:
            pass

        usernames: set[str] = set()
        for ev in events.values():
            for k in (ev or {}).get("kills") or []:
                for who in (k.get("killer"), k.get("victim")):
                    if who:
                        usernames.add(str(who))
            for who in ((ev or {}).get("player_derived") or {}):
                usernames.add(str(who))
        for u in usernames:
            try:
                p = repo.resolve_player_by_username(u)
            except Exception:
                p = None
            if p is not None and getattr(p, "is_team_member", False):
                ours.add(u.strip().lower())
                display[u.strip().lower()] = p.name

        return (ours or None), display

    # =====================================================
    # DATA INSPECTOR TAB
    # =====================================================

    def _build_inspector_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)

        info = QLabel(
            "Raw stored data for every round and player in this match. "
            "Use this to verify kills, deaths, operators and gadgets were saved correctly."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #888; font-size: 11px;")
        layout.addWidget(info)

        refresh_btn = QPushButton("↺  Refresh Inspector")
        refresh_btn.setMaximumWidth(180)
        refresh_btn.clicked.connect(self._refresh_inspector)
        layout.addWidget(refresh_btn)

        # Round summary table (one row per round)
        round_label = QLabel("Rounds stored:")
        round_label.setStyleSheet("font-weight: bold; margin-top: 4px;")
        layout.addWidget(round_label)

        self._inspector_rounds = QTableWidget(0, 6)
        self._inspector_rounds.setHorizontalHeaderLabels([
            "Round #", "Side", "Site", "Outcome", "Players w/ Stats", "Resources"
        ])
        self._inspector_rounds.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for col in (0, 1, 3, 4, 5):
            self._inspector_rounds.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.ResizeMode.ResizeToContents
            )
        self._inspector_rounds.setAlternatingRowColors(True)
        self._inspector_rounds.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._inspector_rounds.verticalHeader().setVisible(False)
        self._inspector_rounds.setMaximumHeight(180)
        layout.addWidget(self._inspector_rounds)

        # Player stats table (one row per player per round)
        stats_label = QLabel("Player stats stored (one row per player per round):")
        stats_label.setStyleSheet("font-weight: bold; margin-top: 8px;")
        layout.addWidget(stats_label)

        cols = [
            "Round", "Side", "Player", "Operator",
            "K", "D", "A",
            "Eng Taken", "Eng Won",
            "Ability Used", "Gadget", "Gadget Used",
            "Plant Att.", "Plant Succ."
        ]
        self._inspector_stats = QTableWidget(0, len(cols))
        self._inspector_stats.setHorizontalHeaderLabels(cols)
        # Stretch player and operator columns
        for col in range(len(cols)):
            self._inspector_stats.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.ResizeMode.ResizeToContents
            )
        self._inspector_stats.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._inspector_stats.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._inspector_stats.setAlternatingRowColors(True)
        self._inspector_stats.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._inspector_stats.verticalHeader().setVisible(False)
        layout.addWidget(self._inspector_stats)

        return w

    def _refresh_inspector(self) -> None:
        match_id = self.match_dropdown.currentData()
        if match_id is None:
            return

        self._inspector_rounds.setRowCount(0)
        self._inspector_stats.setRowCount(0)

        try:
            from database.repositories import Repository
            repo  = Repository()
            match = repo.get_match_full(match_id)
            if match is None:
                return

            from analysis.dashboard_stats import load_events_by_match, team_name_aliases
            from analysis.match_builder import load_round_positions
            from analysis.metrics_engine import plants_by_player
            from analysis.team_usage import drones_used, reinforcements_used
            positions = load_round_positions(repo.db, match_id)
            events    = load_events_by_match(repo, [match_id]).get(match_id, {})
            aliases   = team_name_aliases(repo)

            for r in match.rounds:
                # Round row
                rr = self._inspector_rounds.rowCount()
                self._inspector_rounds.insertRow(rr)
                self._inspector_rounds.setItem(rr, 0, QTableWidgetItem(str(r.round_number)))
                self._inspector_rounds.setItem(rr, 1, QTableWidgetItem(r.side.capitalize()))
                self._inspector_rounds.setItem(rr, 2, QTableWidgetItem(r.site or "—"))
                outcome_item = QTableWidgetItem(r.outcome.capitalize())
                outcome_item.setForeground(
                    Qt.GlobalColor.green if r.outcome == "win" else Qt.GlobalColor.red
                )
                self._inspector_rounds.setItem(rr, 3, outcome_item)
                self._inspector_rounds.setItem(rr, 4, QTableWidgetItem(str(len(r.player_stats))))

                # Resource summary
                res_text = "—"
                pos = positions.get(r.round_number)
                if r.side == "attack":
                    used = drones_used(r, pos, aliases)
                    if used:
                        res_text = f"Drones used: {used.used}/{used.available}"
                else:
                    used = reinforcements_used(r.side, pos)
                    if used:
                        res_text = f"Reinf used: {used.used}/{used.available}"
                    elif r.resources and r.resources.team_reinforcements_used:
                        res_text = f"Reinf used: {r.resources.team_reinforcements_used}/10"
                plants = plants_by_player(events.get(r.round_number))
                self._inspector_rounds.setItem(rr, 5, QTableWidgetItem(res_text))

                # Player stat rows
                if not r.player_stats:
                    # Insert a placeholder row showing no stats
                    sr = self._inspector_stats.rowCount()
                    self._inspector_stats.insertRow(sr)
                    self._inspector_stats.setItem(sr, 0, QTableWidgetItem(str(r.round_number)))
                    self._inspector_stats.setItem(sr, 1, QTableWidgetItem(r.side.capitalize()))
                    placeholder = QTableWidgetItem("⚠ No stats recorded — manual entry not completed")
                    placeholder.setForeground(Qt.GlobalColor.yellow)
                    self._inspector_stats.setItem(sr, 2, placeholder)
                    continue

                for ps in r.player_stats:
                    sr = self._inspector_stats.rowCount()
                    self._inspector_stats.insertRow(sr)

                    gadget_name = ps.secondary_gadget.name if ps.secondary_gadget else "None"
                    shown = ps.player.name.strip().lower()
                    tries = [plants[n] for n in {shown} | set(aliases.get(shown) or ()) if n in plants]

                    values = [
                        str(r.round_number),
                        r.side.capitalize(),
                        ps.player.name,
                        ps.operator.name,
                        str(ps.kills),
                        str(ps.deaths),
                        str(ps.assists),
                        str(ps.engagements_taken),
                        str(ps.engagements_won),
                        f"{ps.ability_used}/{ps.ability_start}",
                        gadget_name,
                        f"{ps.secondary_used}/{ps.secondary_start}",
                        "✓" if ps.plant_attempted or tries else "—",
                        "✓" if ps.plant_successful or any(tries) else "—",
                    ]
                    for col, val in enumerate(values):
                        item = QTableWidgetItem(val)
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                        self._inspector_stats.setItem(sr, col, item)

            # Highlight rows with suspicious zero stats
            for row in range(self._inspector_stats.rowCount()):
                k_item = self._inspector_stats.item(row, 4)
                d_item = self._inspector_stats.item(row, 5)
                if k_item and d_item:
                    if k_item.text() == "0" and d_item.text() == "0":
                        for col in range(self._inspector_stats.columnCount()):
                            item = self._inspector_stats.item(row, col)
                            if item:
                                item.setForeground(Qt.GlobalColor.darkYellow)

        except Exception as e:
            QMessageBox.critical(self, "Inspector Error", str(e))

    # =====================================================
    # RENAME MATCH
    # =====================================================

    def _tag_speakers(self) -> None:
        match_id = self.match_dropdown.currentData()
        if match_id is None:
            QMessageBox.warning(self, "No Match", "Select a match first.")
            return
        from gui.speaker_tagging_dialog import SpeakerTaggingDialog
        dlg = SpeakerTaggingDialog(match_id, parent=self)
        dlg.exec()

    def _rename_match(self) -> None:
        match_id = self.match_dropdown.currentData()
        if match_id is None:
            QMessageBox.warning(self, "No Match", "Select a match first.")
            return

        try:
            from database.repositories import Repository
            repo  = Repository()
            match = repo.get_match(match_id)
            if match is None:
                return

            dlg = QDialog(self)
            dlg.setWindowTitle(f"Rename Match {match_id}")
            dlg.setMinimumWidth(360)
            form = QFormLayout(dlg)
            form.setSpacing(12)
            form.setContentsMargins(16, 16, 16, 16)

            opp_edit = QLineEdit(match.opponent_name or "")
            opp_edit.setPlaceholderText("e.g. Team Liquid, Random Ranked, Scrimmage")
            form.addRow("Opponent Name:", opp_edit)

            maps = repo.get_all_maps()
            map_combo = QComboBox()
            map_combo.addItems(maps)
            current_map = match.map or ""
            if current_map in maps:
                map_combo.setCurrentText(current_map)
            form.addRow("Map:", map_combo)

            btns = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Save |
                QDialogButtonBox.StandardButton.Cancel
            )
            btns.accepted.connect(dlg.accept)
            btns.rejected.connect(dlg.reject)
            form.addRow(btns)

            if dlg.exec() != QDialog.DialogCode.Accepted:
                return

            new_opp = opp_edit.text().strip() or "Unknown"
            new_map = map_combo.currentText()

            with repo.db.get_connection() as conn:
                conn.execute(
                    "UPDATE matches SET opponent_name = ?, map = ? WHERE match_id = ?",
                    (new_opp, new_map, match_id)
                )
                conn.commit()

            self.load_matches(select_match_id=match_id)
            QMessageBox.information(self, "Renamed", f"Match updated: vs {new_opp} on {new_map}")

        except Exception as e:
            QMessageBox.critical(self, "Error", str(e))

    # =====================================================
    # LOAD MATCHES
    # =====================================================

    def load_matches(self, select_match_id: int | None = None) -> None:
        try:
            from database.repositories import Repository
            repo = Repository()
            matches = repo.get_all_matches()

            self.match_dropdown.blockSignals(True)
            self.match_dropdown.clear()

            target_index = 0
            for i, m in enumerate(matches):
                label = f"{m.match_id}: vs {m.opponent_name} ({m.map})"
                self.match_dropdown.addItem(label, m.match_id)
                if select_match_id is not None and m.match_id == select_match_id:
                    target_index = i

            self.match_dropdown.blockSignals(False)
            if matches:
                self.match_dropdown.setCurrentIndex(target_index)
                self._load_rounds_tab(matches[target_index].match_id)
                self._refresh_inspector()
                self._load_film_room(matches[target_index].match_id)
                self.sensitivity_view.set_match(matches[target_index].match_id)

        except Exception as e:
            QMessageBox.critical(self, "Error", str(e))

    def _on_match_changed(self, index: int) -> None:
        match_id = self.match_dropdown.currentData()
        if match_id is not None:
            self._load_rounds_tab(match_id)
            self._update_summary_bar(match_id)
            self._refresh_inspector()
            self._load_film_room(match_id)
            self.sensitivity_view.set_match(match_id)

    # =====================================================
    # RUN ANALYSIS
    # =====================================================

    def run_analysis(self) -> None:
        match_id = self.match_dropdown.currentData()
        if match_id is None:
            QMessageBox.warning(self, "Warning", "Select a match first.")
            return

        self._run_btn.setEnabled(False)
        self._run_btn.setText("⏳ Analyzing...")
        self._summary_label.setText(
            "🤖 Loading AI model (first run may take 30–60 seconds)..."
        )

        from PySide6.QtCore import QThread, QObject, Signal as QSignal

        class _Worker(QObject):
            done     = QSignal(dict)
            failed   = QSignal(str)
            progress = QSignal(str)

            def __init__(self, ctrl, mid):
                super().__init__()
                self._ctrl = ctrl
                self._mid  = mid

            def run(self):
                try:
                    result = self._ctrl.fetch_match_intel(self._mid)
                    self.done.emit(result)
                except Exception as e:
                    self.failed.emit(str(e))

        self._analysis_thread = QThread()
        self._analysis_worker = _Worker(self.controller, match_id)
        self._analysis_worker.moveToThread(self._analysis_thread)

        self._analysis_thread.started.connect(self._analysis_worker.run)
        self._analysis_worker.progress.connect(
            lambda msg: self._summary_label.setText(f"🤖 {msg}")
        )
        self._analysis_worker.done.connect(self._on_analysis_done)
        self._analysis_worker.failed.connect(self._on_analysis_error)
        self._analysis_worker.done.connect(self._analysis_thread.quit)
        self._analysis_worker.failed.connect(self._analysis_thread.quit)
        self._analysis_thread.finished.connect(self._analysis_thread.deleteLater)
        self._analysis_thread.start()

    def _on_analysis_done(self, metrics: dict) -> None:
        self._run_btn.setEnabled(True)
        self._run_btn.setText("▶  Run Analysis")
        match_id = self.match_dropdown.currentData()
        try:
            self._display_metrics(metrics)
            summary = metrics.get("ai_summary", "")
            if summary:
                self._intel_match_text.setPlainText(str(summary))
            player_intel = metrics.get("players", {})
            self._display_player_intel(player_intel)
            self._load_rounds_tab(match_id)
            self._update_summary_bar(match_id)
            self._tabs.setCurrentIndex(0)
            self._summary_label.setText("✅ Analysis complete.")
        except Exception as e:
            QMessageBox.critical(self, "Display Error", str(e))

    def _on_analysis_error(self, message: str) -> None:
        self._run_btn.setEnabled(True)
        self._run_btn.setText("▶  Run Analysis")
        self._summary_label.setText(f"❌ {message}")

    # =====================================================
    # DISPLAY HELPERS
    # =====================================================

    def _display_metrics(self, metrics: dict) -> None:
        self.results_table.setRowCount(0)
        flat: dict = {}
        for key, value in metrics.items():
            if isinstance(value, dict):
                for k2, v2 in value.items():
                    flat[f"{key} → {k2}"] = v2
            else:
                flat[key] = value
        for key, value in flat.items():
            row = self.results_table.rowCount()
            self.results_table.insertRow(row)
            self.results_table.setItem(row, 0, QTableWidgetItem(str(key)))
            self.results_table.setItem(row, 1, QTableWidgetItem(str(value)))

    def _display_player_intel(self, player_intel: dict) -> None:
        self._intel_player_table.setRowCount(0)
        for player_name, feedback in player_intel.items():
            row = self._intel_player_table.rowCount()
            self._intel_player_table.insertRow(row)
            self._intel_player_table.setItem(row, 0, QTableWidgetItem(str(player_name)))
            self._intel_player_table.setItem(row, 1, QTableWidgetItem(str(feedback)))
        self._intel_player_table.resizeRowsToContents()

    def _load_rounds_tab(self, match_id: int | None) -> None:
        self._rounds_table.setRowCount(0)
        if match_id is None:
            return
        try:
            from database.repositories import Repository
            repo  = Repository()
            match = repo.get_match_full(match_id)
            if match is None:
                return
            for r in match.rounds:
                kills  = sum(p.kills  for p in r.player_stats)
                deaths = sum(p.deaths for p in r.player_stats)
                row = self._rounds_table.rowCount()
                self._rounds_table.insertRow(row)
                self._rounds_table.setItem(row, 0, QTableWidgetItem(str(r.round_number)))
                self._rounds_table.setItem(row, 1, QTableWidgetItem(r.side.capitalize()))
                self._rounds_table.setItem(row, 2, QTableWidgetItem(r.site or "—"))
                outcome_item = QTableWidgetItem(r.outcome.capitalize())
                outcome_item.setForeground(
                    Qt.GlobalColor.green if r.outcome == "win" else Qt.GlobalColor.red
                )
                self._rounds_table.setItem(row, 3, outcome_item)
                kd_text = f"{kills} / {deaths}" if r.player_stats else "no stats"
                self._rounds_table.setItem(row, 4, QTableWidgetItem(kd_text))
        except Exception as e:
            print(f"[AnalysisView] Rounds load error: {e}")

    def _watch_round(self, row: int) -> None:
        """The round replay of the chosen round (the first one with movement when none is chosen)."""
        match_id = self.match_dropdown.currentData()
        if match_id is None:
            return
        item = self._rounds_table.item(row, 0) if row is not None and row >= 0 else None
        round_number = int(item.text()) if item and item.text().isdigit() else None
        from database.repositories import Repository
        from gui.replay_launch import open_replay
        open_replay(self, Repository(), match_id, round_number)

    def _update_summary_bar(self, match_id: int) -> None:
        try:
            from database.repositories import Repository
            repo  = Repository()
            match = repo.get_match_full(match_id)
            if match is None:
                return
            wins   = sum(1 for r in match.rounds if r.outcome == "win")
            losses = sum(1 for r in match.rounds if r.outcome == "loss")
            result = match.result or "In Progress"
            stats_count = sum(len(r.player_stats) for r in match.rounds)
            stats_note = f" | {stats_count} stat rows" if stats_count else " | ⚠ no player stats"
            self._summary_label.setText(
                f"vs {match.opponent_name}  |  Map: {match.map}  |  "
                f"Score: {wins}–{losses}  |  Result: {result.upper()}{stats_note}"
            )
        except Exception:
            pass

    # =====================================================
    # GENERATE REPORT
    # =====================================================

    def generate_report(self) -> None:
        match_id = self.match_dropdown.currentData()
        if match_id is None:
            QMessageBox.warning(self, "Warning", "Select a match first.")
            return
        try:
            path = self.controller.regenerate_report(match_id)
            QMessageBox.information(self, "Report Generated", f"Saved to:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "Report Error", str(e))