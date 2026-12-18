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
5. **Repair before adding.** A `finished` branch that is not in `main` was
   refused by the publish checks. Read why, fix it and publish it before
   starting anything new; rule 3 still limits the attempts.
6. **Always leave a line.** Add the row with the first commit (outcome
   `started`) and update it before publishing.
7. **Stay on the goal.** The routine works on the app and its growth. Gamebook
   tasks (`TASK-312` to `TASK-364`) are out of its scope unless the user asks.

Outcomes: `started`, `finished`, `interrupted`, `refused`, `reverted`,
`nothing`. A `finished` run whose branch is in `main` is live.

## Numbers

`git fetch origin growth-data && git show origin/growth-data:latest.json` gives
this week's totals; `snapshots/` keeps the earlier weeks. Read `readingNotes`
first. If the file is missing or older than two days, say so in one line,
decide nothing on numbers (no A/B conclusion, no removal) and choose the work
from the "Next steps" in `doc-2`. The first export on 2026-12-18 was refused
by its own credential check; it starts working when `TASK-262` is solved.

Use the numbers to choose the work and to judge the last change. Close an A/B
test only with `abs(zAgainstMostSeen) >= 1.96` and `enoughPeople` on both sides,
one test per run, following `.claude/commands/analytics-optimize.md`. Record
every reading that changes a decision as an ADR.

## Going live

1. Work on `routine/weekly-YYYY-MM-DD` and push after every step.
2. When the work is finished and checked, update the row below and push a last
   commit whose message contains `[publish]`. `routine-publish.yml` then tests
   the merge, deploys it and checks the site (`ADR-171`).
3. Wait for the result: `git fetch origin main` and check that the branch is in
   `main`, or read the run with `gh api`. On a refusal, fix and push a new
   `[publish]` commit, twice at most.
4. After a revert, the old commits are already part of `main`'s history: start
   a new branch from `main`, revert the revert commit, fix, publish again.
5. Never put `versionCode`, Terraform, workflows, dependencies or agent rules
   in a routine branch: the whole change would be refused. Create a task.

## Runs

| Date | Area | Task | Attempt | Outcome | Notes |
|---|---|---|---|---|---|
| 2026-12-16 | sharing | TASK-388 | 1 | interrupted | Stopped by the weekly usage limit; nothing was pushed, so the work restarts from zero. |
