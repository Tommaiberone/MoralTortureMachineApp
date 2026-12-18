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

1. **Read before choosing.** Read this table on `main` and on every
   `routine/weekly-*` branch not merged yet. A task that already has a
   finished branch counts as taken, even if `main` still shows it as To Do.
2. **Change area.** Do not pick the area of the last run. The areas are:
   `sharing` (invites, Duel, share cards), `retention` (reasons to come back),
   `entry` (SEO pages, first minutes of play), `content` (dilemmas, results,
   archetypes), `store` (Google Play listing), `quality` (tests, debt, speed).
   The same area twice in a row is allowed only to finish interrupted work.
3. **Two attempts at most.** After two runs without a finished result, set the
   task to Blocked with the reason and choose another one.
4. **A refused idea stays refused.** Do not propose again what the user closed
   without merging, or what an ADR rejected, unless new facts are cited.
5. **Do not pile up.** With two or more finished pull requests waiting for
   review, start no new feature: use the run to check that they still merge
   with `main`, then report.
6. **Always leave a line.** Add the row with the first commit (outcome
   `started`) and update it at the end. Local sessions update the outcome when
   they merge or close the pull request.
7. **Stay on the goal.** The routine works on the app and its growth. Gamebook
   tasks (`TASK-312` to `TASK-364`) are out of its scope unless the user asks.

Outcomes: `started`, `finished`, `interrupted`, `merged`, `closed`, `nothing`.

## Runs

| Date | Area | Task | Attempt | Outcome | Notes |
|---|---|---|---|---|---|
| 2026-12-16 | sharing | TASK-388 | 1 | interrupted | Stopped by the weekly usage limit; nothing was pushed, so the work restarts from zero. |
