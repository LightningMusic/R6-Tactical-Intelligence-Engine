# Lessons

What went wrong in this project, what fixed it, and what not to repeat. Read this at the start of a session, after
ROADMAP.md. At the end of a session, append the day's lessons: dated, one to three lines each, with the commit that
fixed it. Merge repeats instead of adding them again, and keep the whole file short.

Format: `date - what went wrong - what fixed it - rule`.

## 2026-12-30 - the recording's HUD is data
- The Casino floor question was asked twice and he didn't remember. His recording already had the answer: the game
  prints a room label for every ping and for where you stand, and the loading screen names the map. Rule: before
  asking him where something was, read the HUD in the recording (ping feed, location label, map name, drill timer).
- Whisper segment starts drift across long pauses (one segment "started" 5 minutes before its words). Rule: for exact
  moments, re-run the stretch with word timestamps.
- Map Training saves no replay, so a walk done there leaves only the recording.

## 2026-12-29 - a second witness for every new reading
- "Packets stop beside the owner" looked like a pickup, but it also fits launched and wall-set gadgets (the owner is
  always near those), and the app's first run marked S.E.L.M.A.s and a Gu. The owner's counter going back up at that
  moment (16 of 20 vs 1 of 81) is what made it trustworthy, and limiting it to gadgets that showed both removed the
  rest (626b760). Rule: a new event needs a second, independent signal and a control rate before it goes in the app.
- A probe that found nothing first got its own lookup wrong (`name_slots` per round names only the dead: n = 1).
  Rule: when a test shows n near zero, check the join before reading the result.
- The v18 run log's hash was blank under Windows PowerShell; pwsh prints it. Rule: start the re-read script with pwsh.
- The record said three of five denial rounds were "confirmed"; Elijah says none were (he doesn't remember rounds that
  precisely). Rule: an answer about a specific past round is a lead, not ground truth; give him the recording time so
  he can watch it, and keep it unconfirmed until he has.
- The same claymore count was given as "18 kills" (Stats tab) and "18 hurt, 17 killed" (denial) without saying they
  were different measures. Rule: when a number repeats under a new method, reconcile it event by event before sending.
- A flag bit read as "destroyed" on one gadget meant "switched off" on another (claws, batteries: 0x08C0/0x0880 then a
  pair ~15 s later). Rule: check whether the entity keeps sending packets after a "destroyed" flag.

## 2026-12-28 - a background job killed by its own parent
- A v14 job ran build + re-read from one PowerShell script: the build was "not recognized" (twice: v14 and v15), and
  stopping the script killed the re-read, whose `>` log PowerShell itself was piping (it had already written rounds
  into the copy). The real cause of "not recognized": this shell sets `NoDefaultCurrentDirectoryInExePath=1`, so `cmd`
  never runs a bare `build_and_deploy.bat` from the current folder whatever the working directory. Rule: call batch
  files by full path (or `.\name.bat`); start each long job with `Start-Process -WorkingDirectory ...
  -RedirectStandardOutput`, so the child owns its log; after stopping anything, check its children and re-copy a work
  database they touched; check the build log's first lines a minute after starting, not at the end.
- A join that can match two inputs to one record will, sooner or later: the fire backfill's roster + time join wrote a
  second game of the same night over four spring matches, unnoticed through six re-reads (each log showed "-> match
  147" three times). Rule: when writing derived data onto stored rows, check a field both sides carry (here the
  operators) before writing, and scan run logs for one target written from two sources.
- Two independent readings of the same thing (charge counter vs objects) found three wrong ids, a duplicated entity
  and the bad join in an afternoon. Rule: before trusting a new decode, find a second path to the same count.
- Elijah's guess for two batteries dying together (Kali or a frag) became the test, not the answer: an Impact EMP
  landed there, and both came back on 9 s later. Rule: test a guess against what else was at the spot, then report.
- The v17 re-read was started, stopped and restarted twice to add more code (fire rule, then Flores/Zero), about 30
  min lost. Rule: finish and score every change on the cached evidence first, then start the heavy re-read once.
- A PowerShell-built Python file failed to parse: `"$nlABIL"` reads as one variable named `nlABIL`. Rule: write
  `${nl}` (or a here-string) when a variable touches text.
- Timing a late-stream offset with the movement/frame clock printed every time as 0 (it clamps the late stream to the
  round's end; damage.late_clock's own docstring says so). Rule: frame clock for movement-stream offsets, late_clock
  (whole seconds, minus 0.6) for the late stream, and check which one an offset is in first.
- The Razorbloom fix came from contrast, not from reading one record: every u32 before each labelled health write,
  ranked by "before gadget hits" vs "before bullet hits", found the blast mark in one run. Rule: when a label set
  exists, rank candidate bytes against it before hand-reading hex.

## 2026-12-27 - one flag, several meanings
- The 0x800 "destroyed" bit checked out for wire, but the same bit lands on every Gu the moment it lands (it's the
  projectile entity) and on a mat when it catches someone; on a battery it is an EMP switch-off (again 9 or 15 s later),
  on a camera it repeats every few seconds (2026-12-28). Rule: validate a decoded field per gadget kind before counting
  it for that kind (count how often it repeats per item); don't carry one kind's meaning over.
- Keying gadgets by Python `id()` merged events from different rounds (ids are reused once an object is freed). Rule: key
  records by their data (match, round, kind, time, spot), never by object identity.
- A 95-point "wire kill" was a bullet with no shot in the replay. Rule: check a credited amount against what the gadget
  can do before using it as evidence.
- "Blitz shot the wire from 6 m" went to Elijah as a candidate; barbed wire can't be shot. It was a gas pipe 1.5 m away,
  provable from the prop's own packet. Rule: before offering a cause, ask whether the game allows it; when two gadgets
  die on one tick, look for an explosion first.
- A wall map from "where nobody walked" looked reasonable on the plan but called 1 in 5 real gun lines blocked once
  tested. Rule: test a derived map against events that prove open space (hits) before using it to judge anything.
- Elijah was asked how wire breaks and what kills a Thermite charge; a wiki answers both. Rule: look base mechanics up
  online first (note the source's date), ask him only on conflicts, data that doesn't fit, or his intent.
- The first "Bandit battery" ids were his death drops, already listed in DEATH_DROPS. Rule: check the known lists
  (DEATH_DROPS, TYPES, ITEM_IDS) before testing a candidate id.
- 7 charge kills were credited to claws by distance; opened charges had a claw that close just as often. Rule: a
  proximity credit needs the same check on the cases where the effect did not happen; prefer a timing link (the
  battery's switch-on 0.04–0.07 s before the kill) over distance.

## 2026-12-27 - two causes at one drop
- Item credit let wire beat a shooter but kept Nitro and grenades behind any shot in the window, so the same blast
  counted as a gadget or a gun depending on who else was firing; Elijah called it an inconsistency. Stream distance from
  the shot to the health write decides it for every kind (9f06bde). Rule: when two causes can claim one event, find the
  evidence that tells them apart and apply it to every kind, not a per-kind exception.
- A killing hit the replay never wrote has no stream place, so "no shot near" came out true for a killer who did fire.
  Rule: a missing measurement is unknown, never the answer that happens to fit.
- Counting "not booked as a gun" as gadget kills made 14 bullet kills look like gadget kills; they were unknown (no shot
  of the killer's in the replay). Rule: score each booking path on its own, never a "not this" bucket.

## 2026-12-24 - a report full of typed-in numbers
- The 12-18 player report had about 40 numbers typed into its sentences; rebuilding it meant finding each one by hand,
  and three no longer held ("kills a death tripled", "lead grew on three of four", "December mostly unranked"). Now
  every number in its text comes from the data. Rule: a report that will be rebuilt computes its prose numbers.
- Its moment cards carried a private copy of the step 2 damage rules, so steps 9 and 10 never reached them. Rule: a
  report reads credit from the app's own code (the trace), never from a copy of it.
- A step note said "8 Ranked games" for a night of Unranked and an unnamed playlist. Rule: take a game's type from the
  stored match_type, never from memory of the night.
- A narrow screenshot looked cut off; headless Edge won't go below 492 px. Measure scrollWidth before calling a page
  broken.

## 2026-12-26 - the replay had its own clock all along
- The round header's 380 KB "binary bulk" was a frame-time table, and the body's frame blocks carry its entry number:
  exact times for every movement packet. The interpolated clock had been off by 1-3 s (up to 7) in places, and the
  1.3 s "late-stream lag" was mostly that error (0.6 s on the real clock); friendly-fire credits doubled at 18 of 18
  right (bbec40b). Rule: when an unexplained structure is most of a file, decode it before tuning anything around it.
- A re-read logged "shot direction failed:" with an empty message; it was a StopIteration from `next()` in old code,
  not memory as first guessed (851b3fc). Rule: log the exception type (repr), never just str(e).
- Secondary gadgets (307dadb): voting names for the "unidentified" placed objects looked like progress (50% named), until
  checked against stats.cc's damage hits: 3 of 61 had such an object near them at all. Dumping every entity at a hit's
  source point showed the real thing in one step: each charge is its own pre-made item, parked at (0, 0, -100) until
  thrown, with its whole flight. Rule: check a decode against an independent labelled event (a hit point) early, and when
  nothing is there, look at what *is* there, unfiltered, before refining the decode.
- Elijah's guess ("each gadget probably has a unique ID") was right, one level finer than expected: per operator.
- The id table first scored 97.4% because labels were only present for one kind of round: when an operator's other
  options have no loadout value, those rounds come out "unknown" and dropping them made Fuze's Cluster Charge look like
  a 100% Hard Breach Charge. Rule: when measuring purity against labels, count the unlabelled cases against it; missing
  labels are rarely missing at random.
- I adjusted the id rules after seeing the test's errors (unlabelled rounds, Sentry's two secondaries). The reasons stand
  on their own, but the test is no longer blind. Rule: say so next to the number, and recheck on new labelled games.
- Step 8's ability table had several operators' secondaries as their ability (Thorn's wire as Razorbloom...): naming by
  "this operator is in every round it shows up in" can't tell an operator's own secondary from their ability. Rule: an
  id is an operator's ability only if it also appears in rounds with each of their other loadouts.
- `test_key_selection::test_the_answer_is_remembered_for_a_while` fails once the PC has been up ~12 days: it fakes the
  monotonic clock as TTL + 1e6 s. Not a regression; it needs a clock offset relative to the real one.

## 2026-12-24 - two clocks mixed for weeks
- Positions (movement clock, pinned to the kill feed) were read at late-stream times (shots, health), which are
  written about 1.3 s after the event. The friendly-fire facing rule scored "about half right" and was switched off,
  and the "toward an enemy" share called a quarter of all shots aimless; read at the shot's own moment they are 9 of 9
  right and one in six (ecf3d09, d2341d2). Found by testing the yaw against stats.cc's shot directions, not by tuning a
  rule. Rule: before any rule mixes two streams, check both clocks against an outside source; when a rule fails, check
  its timing before its thresholds.
- My first pitch test read the hand transforms 1.8 s late too; on 171 hits one value reached r = 0.39 and looked like a
  lead. Aligned, over 1,797 hits, nothing passed 0.11. Rule: confirm the alignment on something known (yaw) and use
  the whole labelled set before reading anything into a correlation.

## 2026-12-23 - the hand report, rebuilt as code
- Turning the 12-21 review into a tool showed what by-hand work drifts on: the alive counts mixed "before" and "after"
  his death, and one re-peek was missed. Rule: when a hand analysis will be repeated, write its rules down as code and
  test the code against the hand numbers. Where they differ, find which one is wrong; don't assume it's the code.
- Two quotes were said 6 s before the death, mid-fight. Rule: start a "what was said at the moment" window before the
  moment, not at it.
- `Start-Process -ArgumentList` with `+` between strings fails ("positional parameter"); build the argument string in
  a variable first.
- Elijah's CPU at 100% during the 12-21 games was an agent's work running at the same time, not a fault in his PC.
  Rule: before calling a slowdown during a session a PC problem, ask whether an agent was running.
- Step 13 (fights from the replay): the first comparison with stats.cc looked fine on the headline numbers but "hit
  first and lost" over everyone was 59 against 91. Printing the fights that disagreed showed the cause in minutes:
  the dying player's last hit is credited to nobody or written after their death. Rule: when a new number mostly
  agrees with a reference, print the cases that don't before trusting the totals; the rest of the agreement can hide
  a one-sided bias. Three of my own test expectations were wrong (miscounted fights), not the code: count the
  fixture by hand once more before "fixing" code to a test.
- `py` starts a child python.exe; setting the launcher's priority doesn't reach it. Set the child's priority too.
- The gas pipe, open since 12-21 as "needs a replay where someone shoots a known pipe at a known time": stats.cc's
  labelled hits already had one (its damage type "gas-pipe-fire", with a source point). Rule: before writing that
  research needs new data, search the labelled data we already hold for the event.
- A friendly-fire rule scored 12 right, 1 wrong after trying several knobs, but only 2 of 3 on one night. Rule: split
  a hand-tuned score by night (or match) before trusting it; a rule found on the data it is scored on needs a second
  set.

## 2026-12-22 - recorded more than asked, deployed less than built
- A desktop capture was added under the game to fill the black minutes before OBS hooks Siege; Elijah didn't want the
  screen recorded at all, and those minutes don't matter. Removed from the code and the stick's OBS.
- The server deploy failed twice: `r6ctl.ps1` syncs a fixed list of folders, so a new folder needs that list AND the
  Dockerfile's dockerignore (2075642).
- Weeks of friendly-fire rules scored about half right; Elijah's remark that one night had lots of team kills gave a rule
  right 22 of 23 (the feed names the killer).
- Rule: never widen what a recording captures without asking; when a folder is new to the server, check the sync list;
  ask the player where good data is before mining blind. (PowerShell: `git commit -F -` with a here-string commits a
  partial pathspec - write the message to a file.)
- Team kills going live: the stick copy failed on 3 locked DLLs because the stick's OBS was still open from the night
  before (the analyzer starts it but leaves it running when it closes). Checked that nothing was recording, closed it,
  re-ran. A full test run was started with the wrong `--deselect`, which could have woken Ollama; stopped it in time.
  A merge marker (`<<<<<<< HEAD`) had sat in ROADMAP.md since the step 10 branch merged main. Rule: before a stick
  copy, look for processes running from the stick; take the two Ollama deselects from memory, never type them from
  recall; grep for conflict markers after every merge.
- Two "team kills" were enemies: a respawn mode lets both teams pick any operator, and the Stats tab judged teammates
  by operator side (326670f). Rule: decide teams from the replay's teams, never from the operators' side.
- The OBS "game" track turned out to be desktop audio holding Discord and the mic too. Rule: before reading a track
  as one voice, check it against the others for duplicates.
- A long job started as a background tool command risks the tool's 10-minute limit, and Git Bash could not start
  processes all day. Rule: start jobs over ~10 min with Start-Process (log to a file) and use PowerShell when Bash
  fails to fork.
- faster-whisper could not open audio with this PC's PyAV. Rule: hand it a numpy array from an ffmpeg-made wav.

## 2026-12-21 - labels and pictures nobody had checked
- "Hatch" had stood in the code since October for what are the bomb spots, and the hand-lined Chalet plan sat 6 m off
  under every heatmap drawn on it. Both came out by comparing with something the game itself says (room names, plants).
- 171 test errors were a locked temp folder and the wrong Python, not the code. `py -3.12` has pytest but not PySide6 or
  discord; `.venv` has those but not pytest. Put `.venv\Lib\site-packages` at the end of the path and give each
  parallel part its own `--basetemp`.
- Rule: check a provisional label or a hand-made alignment against an independent source before building on it.
  (Done again for the three mislabelled matches: the stored bomb-site names agreed with the plan fit before renaming.)
- `PYTHONPATH=.venv\...` puts `.venv` FIRST and pytest dies on a plugin import. Use a tiny runner that does
  `sys.path.append(<.venv site-packages>)` and `sys.path.insert(0, <repo>)`, then `pytest.main()`. Without it the Qt
  tests are skipped, not failed, so "13 known failures" alone doesn't mean they ran.

## 2026-12-20 - two measurements were wrong before they were right
- stats.cc's timestamps were read as milliseconds; they are whole seconds, so only 120 of 1,418 hits lined up until
  one round's raw values were printed.
- A "before" number was taken by setting aside two changed files but not a third that calls them: the old code failed
  quietly and the baseline came out 15.1% instead of 7.3%.
- Rule: look at the raw values of any new data source before using it, and when measuring before and after by setting
  changes aside, set aside every file that calls the changed code, then check the before number against the last one
  on record.

## 2026-12-19 - a scripted edit emptied the roadmap
- Commit 8764e10 deleted all 367 lines of `docs/ROADMAP.md`; 0847559 restored it from the commit before.
- Rule: after any scripted edit of a document, look at `git diff --stat` before committing. A big drop in line count
  is a mistake until shown otherwise.

## 2026-12-18 - a drive letter picked the wrong drive
- A one-drive lookup returned a bare string, so indexing it gave a single letter, and the PC's OBS 32.2.2 was copied
  over the stick's 32.1.1 (476ae4c). The companion stick was put back file for file.
- Rule: find the sticks by label and size, require exactly one match, and refuse otherwise. Never rely on a drive
  letter such as F:.

## 2026-12-18 - recordings were a black picture with sound
- From 2026-12-11 every recording the stick's portable OBS made had no game picture: the recorded scene held only
  the two voices (b74fd38, found by checking frames).
- Rule: judge a recording by looking at frames, not by the file existing. The Start self-check now warns when the
  game capture is missing from the recorded scene.

## 2026-12-17 - the deploy skipped too much
- The deploy skipped every folder named `data`, so library folders such as sklearn and torch never reached the stick
  (8c2f9c4).
- Rule: exclude by full path (the stick's own data and exports), never by a folder name.

## 2026-12-16 - a session recorded nothing
- "Set up OBS scenes" had put the R6 scenes in the user's own collection, so Start stayed on a profile whose folder
  does not exist on that PC (09a1b4a).
- Rule: after Start, confirm OBS really is recording and say so. The status line shows NOT RECORDING otherwise.

## 2026-12-16 - a game update broke the attacker lookup
- The bytes between an attacker's id and body changed (21 04 FF to 21 01 FF), no attacker was named, and the
  fallback threw the attacking team away as gadgets: 7 of 11 rounds on 2026-12-15 were wrong (aafc131).
- Rule: after any Siege update, check one known match against the stats.cc overlay, then run
  `scripts/reread_replays.py` over the stored matches.

## 2026-12-15 - headline numbers were wrong
- Man-advantage read 38 rounds of the server's 463 because the sides came from who was linked in Settings, not from
  the replay (3ce53f4). Damage was credited to the wrong player 26% of the time before it was checked against two
  real matches (0a16776).
- Rule: take sides and credit from the replay itself, check new numbers against a known source, and show "not
  measured" instead of a 0% that looks like a result.
