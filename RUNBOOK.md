# R6Analyzer — Runbook & Architecture Orientation

**Purpose:** a fast-to-reload map of the whole system — what the pieces are, where the code is, how
to run each, and how they connect. `Foundation_V5.md` is the deep as-built source of truth (and its
§14 is a changelog through ~2026-10-14); this file is the short orientation plus a **post-V5
changelog** for what's changed since. Keep this updated as the system changes.

_Maintained by Claude; last updated 2026-12-07._

---

## 1. The five deliverables (one repo)

| Piece | What | Who runs it | Entry point |
|---|---|---|---|
| **R6Analyzer.exe** (client) | PySide6 desktop app: OBS control, `.rec` import, local DB, dashboards, upload | Host (Elijah) only, from the USB stick | `main.py` → `gui/main_window.py` |
| **Server** | FastAPI + Whisper + Ollama + dashboard/`/join`/`/solo`/`/review`/`/replay` pages | Always-on, Docker in WSL2 (`R6Host`) | `server_main.py` → `server/main.py` (uvicorn) |
| **`/join` browser recorder** | Web page: teammate opens invite link, records own mic, uploads | Every teammate except stick users | `server/static/join.html` |
| **R6Voice.exe** | Tiny Windows mic recorder + uploader | Optional | `voice_recorder/` (`r6voice.py`) |
| **R6Companion.exe** | Drives a portable OBS on a stick PC; follows the host; ships audio | Stick users (host's stick, James's) | `companion/core.py` (+ `companion_app.py` UI) |

The client works fully standalone with no server. With a server configured it just uploads the
`.r6session` package after a match and the host can leave.

## 2. Data flow (mental model)

```
HOST PC (USB client)                         SERVER (Docker/WSL2)                 TEAMMATES
  OBS (3 audio tracks) ── record ──┐                                              /join browser ─┐
  .rec replays (Steam) ────────────┤                                             R6Voice.exe  ───┤ mic chunks
  match ends → .r6session package ─┴── POST /sessions/upload ──► decode+Whisper+Ollama            R6Companion ─┘ (5-min)
  host "recording" signal ─────────── PUT /companion/control ──► relays to companions ◄── heartbeat
                                                      │
                                                      ├─ matches.db (shared schema) + server_matches.db (bookkeeping)
                                                      ├─ comms timeline (align teammate audio to host Discord track)
                                                      └─ dashboard / results at /sessions/{id}/...
```

Client analysis_mode: `local` | `remote` | `automatic` (default: upload when a server is configured;
fall back to full local processing if the server is unreachable — never lose data).

## 3. Subsystem → files

- **Client app (`app/`)**: `config.py` (PATH AUTHORITY — `BASE_DIR` from the exe's folder when frozen;
  `OBS_DIR`/`OLLAMA_DIR` = siblings on the stick; `DATA_DIR` = `<stick>/R6Analyzer/data`),
  `app_controller.py`, `session_manager.py` (recording lifecycle), `sync_coordinator.py` +
  `upload_queue.py` + `uploader.py` + `packaging.py` (the upload chain), `companion_link.py`
  (host↔server recording signal), `server_credentials.py` (build-time embed target, EMPTY in tree),
  `stall_watchdog.py`, `recording_safety.py`.
- **GUI (`gui/`)**: `main_window.py`, `recording_view.py` (drives `OBSController`), `dashboard_view`,
  `match_view`, `analysis_view`, `settings_view`, `export_view`.
- **Analysis (`analysis/`)**: `intel_engine.py` (orchestrates a debrief), `match_builder.py`
  (replay→match; shared client/server), `team_facts.py` (the coded debrief facts + `*_lines` + the
  fixed-order `assemble_report`), `round_detail.py`, `comms_timeline.py`, `voice_align.py`,
  `places.py` (floors + bomb-site model from positions), `metrics_engine.py`.
- **Integration (`integration/`)**: `obs_controller.py` (3-track routing, portable/USB-only launch),
  `whisper_transcriber.py`, `rec_importer.py` (decodes a round → attaches positions/walls/drones/
  gadgets), `replay_utility.py` (gadget charge counts, plant/defuse via weapon-ready flag,
  `read_rec`/`find_controllers`), `positions.py` (body paths), `walls.py`, `drones.py`,
  `drone_owners.py`, `gadgets.py`, `ubisoft_catalog.py` (operator/gadget sync).
- **Database (`database/`)**: `schema.sql` (migrations to V5), `db_manager.py`, `repositories.py`
  (shared), `game_catalog.py` (learns operator/map numeric IDs from replays).
- **Server (`server/`)**: `main.py` (FastAPI app), `config.py` (self-provisions tokens into the
  `/data` volume's `server_config.json`), `auth.py`, `database.py`, `api/v1.py` (the API),
  `dashboard_routes.py` (serves `/`, `/dashboard`, `/join`, `/replay`, `/rooms`, `/review`, `/solo`),
  `services/` (`session_processing`, `comms_service`, `film.py`, `replay.py`, `rooms.py`, `solo.py`,
  `player_stats.py`, `comms_review.py`), `voice_id.py` (Resemblyzer voiceprints), `invites.py`,
  `roster.py`, `static/` (dashboard.html, join.html, replay.html).
- **Companion (`companion/`)**: `core.py` (brain), `companion_app.py` (UI), `obs_link.py`,
  `audio_export.py`, `mic_pick.py` (auto-heal a dead mic), `credentials.py` (EMPTY in tree).
- **Voice recorder (`voice_recorder/`)**: `r6voice.py`, `recorder.py`, `uploader.py`, `credentials.py`.
- **Deploy (`deploy/`)**: `docker-compose.yml`, `Dockerfile`, `r6ctl.bat`/`r6ctl.ps1` (drives the
  server stack), `.env` (gitignored secrets), `README.md`, `r6-dissect-fork.patch`.
- **Build**: `build_and_deploy.bat` (root) + `build_scripts/`; specs `R6Analyzer/R6Server/R6Voice/
  R6Companion.spec`. `r6-dissect/` is the Go replay parser fork (Windows exe bundled in the client;
  Linux build in Docker). The patched exe used for ad-hoc decoding: `r6-dissect/r6-dissect-patched.exe`.

## 4. How to run each piece

- **Client (dev):** `py -3.12 main.py` from the repo. **Deployed:** `Start R6Analyzer.cmd` at the stick root.
- **Server:** `deploy\r6ctl.bat status` | `up` | `down` | `logs server -f` | `pause`/`resume` |
  `rotate-tokens` | `autostart`. Runs as Docker in the `R6Host` WSL2 distro; a scheduled keep-alive
  task holds the distro open (it dies at logoff otherwise, stopping the containers). Read the live
  server data read-only via `wsl -d R6Host -- docker ...` or the `r6_data` volume (see
  `project-server-db-queries` memory).
- **Build + deploy to the stick:** `build_and_deploy.bat` (root). Unattended: set `R6_SKIP_PAUSE=1`
  and invoke by **absolute path** (a background run's cwd isn't the repo), e.g.
  `cmd /c "C:\...\build_and_deploy.bat"`. ~20 min. It builds client+server+voice+companion with
  PyInstaller, stages runtime files, and robocopies to the `R6_PROJ` stick — **preserving `data/` and
  `exports/`** (/XD) and backing up `settings.json`/`matches.db`. Must stay **CRLF** (LF breaks cmd).
- **Night report (after a session, dev PC):** `py -3.12 tools/night_report.py YYYY-MM-DD` (`--transcribe` first
  transcribes the night's OBS recording with Whisper large-v3, ~90 min CPU for 3.5 h; tracks already done are skipped).
  Reads a copy of stats.cc's `%APPDATA%\stats.cc\siege.db`, the R6_PROJ stick's matches.db and recordings; writes
  `D:\R6_Archive\reports\night_<date>\report.md`. Code: `analysis/night_report.py`, `analysis/night_comms.py`.
- **Fights in the Stats tab (step 13):** built from each round's fire record `hit_log`/`shot_log` (fire_enrich v6) by
  `analysis/replay_fights.py`, with the night report's rules. Rounds stored before v6 show no fights until re-read:
  run `scripts/backfill_fire.py --db <copy of matches.db> D:\R6_Archive\replays` on a copy (~70 min, set it to Idle
  priority), check it, then write it back.
- **Tests:** `py -3.12 -m pytest <files> -q`. Two tests can wake real Ollama — deselect them on the
  gaming PC. Expected: a few skips/deselects (Foundation §13).

## 5. How they connect

- **API** `/api/v1` (Foundation §6). Base URL = embedded at build time (`server_credentials.py`,
  written then cleared by the build) or `settings.json`'s `server_url` (**a saved key/url overrides
  the embedded one** — a classic trap after a rotation; the client now `/auth/test`s before sending).
- **Three tokens:** API (host/dashboard), voice (sticks, embedded), invite (per-teammate browser link,
  hashed server-side). Public reach = **Tailscale Funnel** from a 2nd account; Cloudflare dormant.
- **Recording signal:** host client `PUT /companion/control` every minute → companions/browser pages
  read it from their heartbeat reply (they can't be reached directly — school PCs block inbound). 20
  min of host silence → server tells recorders to stop.
- **Uploads:** `.r6session` = a ZIP (`app/packaging.py`) bundling `manifest.json`+`metadata.json`+
  `telemetry.json`+`replays/*.rec`+`audio/*.m4a`. Persist on disk with backoff; idempotent.

## 6. Replay decoding (what we read beyond r6-dissect)

r6-dissect (Go fork) gives the header/killfeed/scoreboard. We decode MORE from the raw zstd stream
ourselves (format notes: wnc-replay/replay-tool; our notes in `R6PosDecode-experiment/FINDINGS.md`):
- **Entity model:** records `[marker 1A/1B/22/23][entity ref, high byte ≥0xF0][00 00 00 00] <props>`;
  props `[hash u32][size byte][value]`, but entity-ref links have no size byte (schema-typed).
- **Gadget use counts** (`replay_utility`): per-player charge counter drops = uses. NOTE: counts are
  bulk-written at round end, so they give totals, **not** use-timing.
- **Plant/defuse + planter** (`replay_utility` / `r6-dissect/dissect/defuse.go`): via the weapon-ready
  flag drop (`0xD48DDCA4`) during the defuser-timer countdown (`22 A9 C8 58 D9`).
- **Positions** (`positions.py`): body paths from `60 73 85 FE` packets; stored per round as
  `derived_metrics.round_<n>_positions` (gzip+base64; `decode_blob`). A still body stops emitting.
- **Walls** (`walls.py`): reinforcements + breaches + charges, inside `positions["walls"]`.
- **Drone ownership** (`drone_owners.py`): controller→pawn→deployable→drone link.
- **Stored per round** in `matches.db` `derived_metrics`: `round_<n>_events` (enriched killfeed:
  kills[t,trade,opening], first_blood, planter, bomb_planted, clutch) and `round_<n>_positions`.
- **NOT recoverable from replays** (verified dead ends): the defuser *carrier* on no-plant rounds, and
  per-use *timing* of consumables. (See `project-replay-extraction` memory.)

## 7. Gotchas (bite-sized; Foundation §15 has more)

- Paths come from `BASE_DIR` (exe folder when frozen), never cwd. OBS/Ollama are stick siblings.
- A `server_url`/`api_key` in `data/settings.json` **overrides** the embedded build values.
- `.bat` files must be **CRLF**. The WSL distro dies without an attached session (keep-alive task).
- Ollama HTTP 500 "failed to allocate CPU_REPACK buffer" = C: commit-limit full, not RAM.
- Kill feed `time` is clock-REMAINING; order by `elapsedSeconds` (`round_<n>_events.kills[].t`).
- Replay timestamps are host-local with a bogus "Z" — convert via the host UTC offset.
- Git: commit to **main** (no branches), stage only our files, never `settings.json`/`matches.db`/
  `queue.json`, don't push unless asked. (`feedback-main-branch-only`, `project-git-state`.)

## 8. Changes since Foundation_V5 (post-2026-10-14)

Foundation_V5 §14 runs through ~Oct 14 (fast transcription, `/solo`). Since then:
- **2026-10-19 `/rooms`** heatmap room-labelling tool (step 1 of room-level positioning).
- **Server map-name fix:** maps left "Unknown" after stick upload → dashboard "Maps that need a name".
- **2026-11-05 Competition gate** (commit `a7546b2`): server debriefs only custom-lobby games
  (`matchType`); pugs skipped; `competitions_only` toggle.
- **2026-11-23 Fast transcription upgraded** small → **faster-whisper large-v3 + VAD**
  (`R6_SERVER_FAST_WHISPER_DIR` → `/data/models/faster-whisper-large-v3`, else slow fallback).
- **2026-11-23 Drone ownership** decoded (`drone_owners.py`); prep-owner coverage ~87%.
- **`/replay`** round-playback viewer (commit `08979d9`); **gadgets** placed-by-spawn-proximity
  (`71ec4ce`, `2f0a357`); **round_detail** backlog metrics (`ff35323`); drone prep-owner link (`34e73d5`).
- **Callout coverage/accuracy**: was the opening-picker (by operator) called out first; `team_facts.callout_accuracy`.
- **2026-12-07 (this session), committed to `main`:**
  - `a4d6805` — debrief facts **`attack_tempo`** (did a body reach the objective; entry→plant
    conversion; who's last in) + **`movement_profile`** (anchor-on-attack stationary %), in
    `analysis/team_facts.py`, surfaced in OBJECTIVE PLAY / POSITIONING.
  - `c097876` + `0fdf637` — **OBS is now USB-centralised**: the stick's OBS runs `--portable --multi`
    with `portable_mode.txt` markers (never touches an installed OBS's `%APPDATA%` config), the app
    counts only the stick's exe as "ours" and connects to the stick's own obs-websocket (port **4466**,
    config in `G:\OBS-Studio\config\...`), not a machine's installed OBS. Rebuilt + deployed to the
    stick 2026-12-07; unverified in a real practice session yet (first Start Session on the practice
    PC is the test — look for "OBS connected").

- **2026-12-16, Sensitivity tab:** `integration/sensitivity.py` (reads Siege's settings, tags matches, opens SensBridge),
  `analysis/sens_results.py`, `gui/sensitivity_view.py`. SensBridge itself is private and git-ignored: a build only
  includes it when `third_party/sensbridge/SensBridge/sensbridge.py` is present.
- **2026-12-16 (evening), a session that recorded nothing:** OBS scenes set up between two sessions landed in
  the user's own collection, so the next Start stayed on a profile whose folder was on another PC. Start now
  always sets the folder and checks that OBS is really recording; scenes go in the R6Analyzer collection.
- **2026-12-16 (later), Aim & Settings:** the Sensitivity tab moved to Analysis > Aim & Settings.
  - `integration/aim.py` reads the sensitivity a player was on from the replay itself, for old matches too. It is saved
    per round as `round_<n>_sens`; `scripts/reread_replays.py` fills it in for stored matches.
  - `integration/pc_setup.py` notes each PC's mouse, DPI, monitor and settings whenever the app opens
    (`data/pc_setups.json` on the stick). Razer mice are asked for their DPI, others are measured with a sheet of paper.
    It writes to Siege's settings file only when "Set this PC up" is pressed, with Siege closed and a copy kept for Undo.
  - `analysis/aim_advice.py` turns one mouse distance (cm per full turn) into the right sensitivity for each PC.
- **2026-12-17, status popup:** F9 (Settings > General) shows whether the session is recording, over the game; Ctrl+F9
  starts a session and never stops one. It also comes up by itself, with a sound, when Siege is on and no session is
  running, and when OBS stops. Six ranked matches had been played without Start being pressed.
  - `app/session_status.py` decides what it says and when, `gui/status_popup.py` draws it, `app/global_hotkey.py` is the
    key. It is a normal window plus Windows' RegisterHotKey: nothing is injected into the game, and it must stay that way.
  - In real fullscreen Windows may not draw it over the game, so it goes on every screen. Not confirmed in a match yet.
  - Matches played while the app was open but not recording are imported at the next Start, without voice.
  - For replays the app never saw: `scripts/import_replays.py --db <matches.db> <folder>`.
- **2026-12-17, Stats tab:** every match on one page with filters. `analysis/stats_page.py` has the numbers and what each
  one means; `gui/stats_view.py` draws them. Scrim or solo needs the match's game type: for matches stored without one,
  run `scripts/reread_replays.py --types-only` on a copy of the database.
- **2026-12-17, map and round replay (roadmap step 5):** the Stats tab has a Map section (`gui/map_view.py`,
  `analysis/heatmap.py`): with a map chosen it draws where the picked players died, got kills or spent the round, one
  floor at a time, on the floor plan. Plans are lined up once on the server's `/rooms` page; the app keeps a copy in
  `data/floor_plans` (`integration/floor_plans.py`, fetched by the button or when older than a week; floors matched by
  height). Analysis > Rounds has Watch round replay: `gui/replay_launch.py` writes `server/static/replay.html` with the
  match inside it to `data/replay_view/replay.html` and opens the browser (no server needed). The server's `/replay`
  takes `?match=&round=&t=`, draws the plan of the chosen floor, and the dashboards link it. Round data for both comes
  from `analysis/replay_data.py`.
- **2026-12-18, operator bans (roadmap step 6):** `integration/bans.py` reads each round's ban list from the replay
  body (r6-dissect doesn't; the record layout and the picture-id table are in that file). The importer stores it as
  derived metric `round_<n>_bans` (an empty list = read, no bans; no row = not read). The Stats tab's Bans table and
  `analysis/opponent_scout.py` count them. Stored matches get theirs with `scripts/reread_replays.py --bans-only` on a
  copy of the database (about 5 minutes for the whole archive). The map vote is not in the replay.
- **2026-12-17, automatic recording:** a session starts by itself while Siege is being played and ends 10 minutes after
  it closes, or after 30 minutes with nobody at the mouse and keyboard plus those 10 (`AutoRecord` in
  `app/session_status.py`; Settings > General turns it off, setting `auto_record`, on by default).
  - It looks for the game's process, not its window, so fullscreen, borderless and windowed are the same. A session
    records sound only (mic + Discord), which the window mode doesn't touch either.
  - It does not start teammates' recorders: Ctrl+F9 or the Start button during the session adds them. A session started
    by hand still starts them at once and is never ended automatically.
  - Pressing Stop is respected until Siege is closed.
  - The separate Game Recording and Stream buttons named a window that doesn't exist; they now name Siege's real one.
    Not tried on a running game yet.
- **2026-12-18, comms, recording and guns on the Stats tab (roadmap step 7):**
  - **Recordings had no picture from 2026-12-11 on.** The recording scene held only mic + Discord; the game capture sat
    in R6_Game, which nothing records (the PC's own OBS had it in the scene by hand; the stick's portable OBS doesn't).
    `ensure_comms_tracks` now puts `R6_Game_Capture` in the recorded scene, sized to the canvas; the Start self-check
    warns when it's missing. So the comment above ("records sound only") is no longer true.
  - Round start times: `integration/rec_header.py` reads a round's plain header (ms, no r6-dissect);
    `scripts/reread_replays.py --times-only` fills `round_times` for stored matches (46 s for the archive), and the full
    re-read now saves them too. They place a moment in the recording: `analysis/vod_index.spot()`. Checked on video:
    12 Nov round 2 starts on the second the stored time says, and a stored death lands on the round clock's second.
  - Comms come from the server: `GET /api/v1/comms/export` (`server/services/comms_export.py`) sends every match's
    speech, flags and opening-pick checks; `integration/server_comms.py` places each on this database's copy of the match
    (`analysis/match_identity.py`) and saves it as derived metric `server_comms`. The Stats tab fetches once when first
    shown and has a button.
  - Stats tab: Shooting (shots a round, shots that hit, damage a shot/round), Guns (each player's gun next to everyone
    else who fired it in the same rounds), Comms (lines/words a round, share of talking, enemy callouts, opening picks
    called), and Moments (kills, deaths, openings, trades, clutches, enemy callouts, uncalled opening picks) with Watch
    (the recording, in the app's own player `gui/video_player.py`, 5 s early) and Replay (the round on the map).
  - The app build now includes Qt Multimedia (ffmpeg plugin) for that player; no VLC needed.

## 9. References

- **Deep as-built:** `Foundation_V5.md` (§3 server runtime, §6 API, §7 credentials, §8 comms pipeline,
  §14 changelog-through-Oct-14, §15 known bugs). `Foundation_V3_2/V4.md` = historical.
- **Latest state / decisions:** the memory index `MEMORY.md` (one line per fact; this is loaded each
  session). Durable produced data/reports: `D:\R6_Archive`.
- **This file:** keep it current — add new subsystems/commands here and bump the date.
