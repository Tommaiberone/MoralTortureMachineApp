---
id: doc-3
title: Weekly Routine Log
type: other
created_date: '2026-12-18 17:40'
---

# Weekly Routine Log

Memory of the weekly cloud routine (Wednesdays, 21:00 Rome). It exists so that
no run repeats an earlier one. Task status stays in `backlog/tasks/`; this file
only records what each run tried and how it ended.

## Rules

The rules shared by every project apply (`REGOLE-COMUNI.md`: «Passata
automatica», «Registro delle passate», «Contro le ripetizioni»). In addition:

1. **Areas.** `sharing` (invites, Duel, share cards), `retention` (reasons to
   come back), `entry` (SEO pages, first minutes of play), `content` (dilemmas,
   results, archetypes), `store` (Google Play listing), `quality` (tests, debt,
   speed).
2. **A refused idea stays refused** also when an ADR rejected it, unless new
   facts are cited.
3. **Stay on the goal.** The routine works on the app and its growth. Gamebook
   tasks (`TASK-312` to `TASK-364`) are out of its scope unless the user asks.

Outcomes are those of `REGOLE-COMUNI.md`: `started`, `done`, `partial`,
`refused`, `reverted`, `blocked`, `nothing`. Rows before 2026-12-20 may use
the older names (`finished` = `done`, `interrupted` = `partial`).

## Numbers

`git fetch origin growth-data && git show origin/growth-data:latest.json` gives
this week's totals; `snapshots/` keeps the earlier weeks. Read `readingNotes`
first. If the file is missing or older than two days, say so in one line,
decide nothing on numbers (no A/B conclusion, no removal) and choose the work
from the "Next steps" in `doc-2`. The export works since 2026-12-18
(`ADR-172`). It runs on Wednesdays at 03:17 UTC: until 2026-12-26 it was
scheduled at 15:17, GitHub started it at 20:40 on 2026-12-23, and the routine
of 20:04 found last week's numbers.

Where to look (since 2026-12-30, `ADR-178`):
- `entryPoints`: search pages against the rest, and each search page on its
  own: how many finish, at which answer they stop, how many make a Duel link or
  a Party Room;
- `party`: rooms that got a guest, before and after the invite button;
- `shares.sinceSharesAreReal`: completed and dismissed shares per surface, with
  the people who arrived from each campaign;
- `funnel`: compare completion with `previous30Days`, never with a snapshot
  older than 2026-12-30.

Use the numbers to choose the work and to judge the last change. Close an A/B
test only with `abs(zAgainstMostSeen) >= 1.96` and `enoughPeople` on both sides,
one test per run, following `.claude/commands/analytics-optimize.md`. Record
every reading that changes a decision as an ADR.

## Going live

`REGOLE-COMUNI.md` («Passata automatica», «Pubblicazione automatica») says how:
branch `routine/YYYY-MM-DD`, push after every step, last commit with
`[pubblica]`. `.github/workflows/pubblicazione-automatica.yml` calls the shared
publishing of the `metodo` repository: it refuses protected files, deleted
backend tests, a changed `versionCode` and dependency changes in
`frontend/package.json`, runs `scripts/controlla.sh` on the merge, deploys with
`deploy.yml` (Google Play off), checks the live site and API, and reverts if
they are not well (`ADR-171`, `ADR-174`).

After a revert, the old commits are already part of `main`'s history: start a
new branch from `main`, revert the revert commit, fix, publish again.

## Runs

| Date | Area | Task | Attempt | Outcome | Notes |
|---|---|---|---|---|---|
| 2026-12-16 | sharing | TASK-388 | 1 | interrupted | Stopped by the weekly usage limit; nothing was pushed, so the work restarts from zero. |
| 2026-12-22 | sharing | TASK-400 | 1 | done | Run asked for by the user, a day early. Same area as the last run, which had published nothing; first card on the board. Hypothesis: rooms stay empty because the lobby only had a code and a QR. Measure: rooms with a guest, 15 of 34 before. Totals from 2026-12-18: no decision on numbers. No live browser check. |
| 2026-12-23 | - | - | 1 | nothing | Run started by hand. `latest.json` on `growth-data` is from 2026-12-18 (5 days old): no decision on numbers, and TASK-389 / TASK-395 cannot be read yet. The last run was `sharing`, so TASK-401 waits; TASK-390 depends on TASK-382 numbers. New user note on the gamebook (generate all chapters and a black-and-white fountain-pen creepy image per dilemma) is out of the routine's scope and needs an image generator that is not free here; recorded as TASK-402 for a person-led session. The first push used `[publish]` but the marker is `[pubblica]` (doc-3). |
| 2026-12-26 | sharing | TASK-403 | 1 | done | Local session with the user, does not count as a run's area. Reading of the 2026-12-23 totals: 24 of 247 new people brought by a player (2 of 215 the week before), few days and possibly few groups. A guest's first own link is now free (`ADR-176`). Test completion fell from 88% to 77% (30 days) and 67% (last week): cause unknown, worth the next run. |
| 2026-12-30 | - | TASK-406 | 1 | done | Local session with the user, does not count as a run's area. Completion was measured wrong and is corrected (`ADR-178`): 77.8% against 89.6% the month before. The drop comes mostly from `/moral-dilemma-game`, which promises a game with friends and opens a solo test: `TASK-407`. |
| 2026-12-30 | entry | TASK-407 | 1 | done | First of several jobs the user asked for tonight. Hypothesis: people who search for a game with friends leave because the page opens a solo test. Measure: `bySearchLanding.moral_dilemma_game_en` (`madeAPartyRoom`, `playedInAPartyRoom`, `finishedATest`); before: 57 of 189 finished a test, 2 made a room. Re-read from 2027-01-13. No live browser check. Auto mode stopped the first push; the user then approved it. |
| 2026-12-30 | content | TASK-408 | 1 | done | Second job of the night. Hypothesis: the site gets no clicks for "moral dilemma questions" because no page has the questions. Measure: people whose first page is `moralDilemmaQuestions`; it needs `TASK-409` to be read on its own. No live browser check. |
| 2026-12-30 | sharing | TASK-389 | 1 | done | Third job. "Spread the guilt" removed (27 completed shares, 0 arrivals), the Daily opens a Party Room first. Measure: Party Rooms made and test completion, from 2027-01-13. The task stays open for clicks missing from the totals (`TASK-409`). No live browser check. |
| 2026-12-30 | quality | TASK-401 | 1 | done | Fourth job. Latecomers join a started room, a wrong code is corrected in place. Measure: joins with `joined_late`, `party_code_rejected`, rooms with a guest (16 of 32 before the invite button, 10 of 17 after). No live browser check. |
| 2026-12-30 | content | TASK-330 | 1 | done | Fifth job, asked for by the user: Case File 6 of the gamebook, the first of 3-10 whose ten dilemmas all exist. The user still has to approve it. Printed answers are in the opposite order from production on five pages until `TASK-371`. |
