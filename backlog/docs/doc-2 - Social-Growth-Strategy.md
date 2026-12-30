---
id: doc-2
title: Social Growth Strategy
type: product
created_date: '2026-07-29 11:22'
---

# Social Growth Strategy

## Product thesis

The product should become a social comparison game rather than a generic social
network. Its promise is: discover how morally compatible you are with friends,
partners, and groups.

The growth loop is:

1. Complete a short set of dilemmas anonymously.
2. Receive a memorable moral archetype.
3. Challenge a specific person through an attributable deep link.
4. The invitee answers the same dilemmas.
5. Both unlock the same comparison.
6. Either participant rematches, shares, or invites another person.

The North Star Metric is **completed challenges with at least two participants
per week**.

## Baseline (1–29 July 2026)

- Approximately 500–800 active monthly sessions.
- 791 sessions fetched at least one dilemma; 585 generated a result.
- Approximate completion proxy: 74%.
- 6,354 dilemma fetches, 6,084 votes, and 851 result analyses.
- 25,582 Lambda invocations at 50 ms average duration, with zero Lambda errors.
- 35,814 CloudFront requests.
- Analytics table: 18,883 items and 6.64 MB.
- AWS billed cost was approximately zero; Groq used its free tier.

This baseline is session-based. True retention and referral attribution require
the identity, profile, challenge, and referral tasks tracked in the backlog.

## Validation gates

| Metric | Initial gate |
|---|---:|
| Short-test completion | at least 60% |
| Result-to-share rate | at least 15% |
| Challenge open-to-complete rate | at least 25% |
| Invitees creating another challenge | tracked and improving each release |
| D7 retention | at least 12–15% before paid acquisition |
| Contextual pack conversion | initial target at least 2% of exposed users |

Do not scale paid acquisition until referral and retention loops are measured.
A subscription is not eligible for launch until the product demonstrates weekly
recurring value and sufficient retention.

## Organic discovery experiment

Non-brand search is a measured acquisition experiment, not an automated content
factory. The initial content cluster has three user intents in English and
Italian: a moral-dilemma test, an ethical-dilemmas explainer, and a
pass-the-phone moral-dilemma game. It must earn visibility through useful,
original pages and a clear first-play CTA; it must not create generic keyword
variants or psychological claims.

The pass-the-phone moral-dilemma game cluster's first-play CTA now starts the
Evaluation flow rather than a dedicated Pass-the-Phone mode, which was removed
(ADR-074, TASK-161/173, 2026-08-07); the landing pages and their search intent
are unchanged.

The weekly SEO report is the decision input. Review Search Console impressions,
position and CTR by non-brand query/page alongside consented GA4 organic
`result_viewed` conversions. After eight weeks of indexed traffic, decide which
one or two pages merit an editorial expansion only when there is evidence of
impressions or qualified completion; do not optimize simply for branded rank.

The demand radar complements this measurement with outside-in signals. It
labels autocomplete wording as directional, Search Console matches as observed,
and Keyword Planner rows as quantified. Prioritize a non-brand idea only after
considering its evidence level, whether the current product truly fulfils the
intent, social-loop potential, and the cost of an original useful experience.

Use the report's classes deliberately: act only on quantified or measured
opportunities; validate a current-fit radar brief before creating material; and
watch weak or future-fit signals. Weekly comparisons exclude branded queries
and need meaningful samples before interpreting a change as a trend.

## Delivery sequence

1. Foundation: finish event coverage, validate web/Android attribution, budgets,
   alarms, and identity safety.
2. Authentication: deploy Google/Cognito, claim anonymous activity, and add
   account lifecycle support without blocking first play.
3. Activation: shorten the test and ship deterministic bilingual archetypes.
4. Persistent profiles and attributable sharing.
5. Moral Duel data model, APIs, comparison UI, deep links, and rematch loop.
6. Retention through a daily dilemma; then Party Room.
7. One-time paid packs, billing, entitlements, and content operations.
8. Distribution experiments only after measurement gates pass.

## Social MVP definition of done

- A visitor starts without an account and receives a persistent archetype.
- They create a personal challenge link.
- An invitee opens the exact challenge and answers the same dilemmas.
- Both participants unlock the same deterministic comparison.
- Either can share or rematch.
- The entire loop is attributable across supported platforms.
- Refresh, deep links, expiry, replay, and mobile fallback are safe.
- Public URLs expose no private data.
- The experience still works when Groq is unavailable.

## Virality plan (2026-12-09)

Owner: Claude as project lead (user mandate 2026-12-09), hard limit zero cost.
Decision record: `ADR-168`. Data: 90 days to 2026-12-09.

### The loop today, measured

| Step | Measured | Reading |
|---|---:|---|
| New identities per week | 190-230 | ~half of new web users now enter from SEO landings |
| Result viewed after starting | ~77% | completion gate passes |
| Result viewer creates a Duel challenge | ~11% | button click; ~8-12% create |
| Duel link opened by the invitee | 123 of 170 creators | copy link and WhatsApp work |
| Invitee joins and completes | 42 of 123 | 34% open-to-complete, gate passes |
| Invitee challenges someone else | 1 of 54 | the loop does not close |
| Daily Moral Crime real shares | 23 of 311 taps | the rest were dismissed or broken |
| Result card real shares | 33, bringing 22 new identities | best ratio when a share completes |

### Where it leaked (fixed in 1.14.0)

1. Links built inside the Android app pointed to `https://localhost` (`TASK-383`).
2. Card shares on Android did nothing; on the web the link was lost with the
   image or the download (`TASK-384`).
3. Share events counted taps, including dismissed and broken shares, so the
   Daily looked like the best share surface when it was not (`TASK-384`).
4. The Duel comparison hid the "challenge someone else" step at the bottom of
   the page and gave spectators nothing to do (`TASK-385`).
5. Spread the guilt and the Party recap sent links with no campaign or no link
   at all (`TASK-384`).

### Rules for virality work

- Repair a loop before adding a new one: a new mechanic leaks through the
  same share layer.
- Measure before/after on completed shares and attributed arrivals, per
  surface. At ~200 new users a week a copy A/B test needs months; keep A/B
  tests for changes large enough to show in a few weeks.
- Every link sent to someone carries a campaign; a share counts only when it
  completes (`doc-1`, Sharing).
- Zero cost: client-side code, existing AWS resources, no paid acquisition
  (`TASK-83` stays closed until D7 passes), no paid services.

### Next steps, in order (updated 2026-12-18, `ADR-169`)

Interim reading 8.7 days after 1.14.0: 100 new players bring about 5 more
(118 of 2216 in 90 days). Repairing the share layer made the numbers true
but has not visibly moved that rate.

Done on the web on 2026-12-18 (`ADR-170`): a Duel link works for a whole
group (`TASK-391`; 35 of 97 guests had found it already taken), and our own
weekly PageSpeed report no longer counts as visitors (`TASK-392`).

Done on 2026-12-26 (`ADR-176`): a guest's first challenge of their own needs no
account, and links made from the comparison screen are counted at last. Compare
from 2027-01-13 (`TASK-403`).

From 2026-12-18 the weekly routine does these on its own with fresh totals
(`ADR-171`, rules in `doc-3`); only Android releases wait for the user.

1. Done on 2026-12-30, re-read from 2027-01-13 (`ADR-179`): the "game with
   friends" search page leads to a game with friends
   (`TASK-407`): it brings the most new people and loses almost half of those
   who start (`ADR-178`).
2. Done on 2026-12-30 (`ADR-180`): one page with real dilemmas and how
   players answered (`TASK-408`), for
   searches where the site already appears without clicks.
3. Decided on 2026-12-30 (`ADR-181`): Spread the guilt is gone, the Daily opens
   a Party Room first; re-read from 2027-01-13 (`TASK-389`). Before: 27
   and 14 completed shares since 2026-12-09, nobody arrived.
4. Done on 2026-12-30 (`ADR-182`): latecomers get into a Party Room
   (`TASK-401`). From 2027-01-05 compare the
   share of rooms with a guest since the invite button with 16 of 32 in the 30
   days before it (`TASK-400`). It is the mode where one person brings the
   most others: 23 people new to the game were Party guests in 30 days.
5. From 2027-01-13: guests who send a challenge of their own (`ADR-176`).
6. Per-surface viral scoreboard on the dashboard (`TASK-388`).
7. Android image share (`TASK-387`).
8. Give the other search visitors a reason to challenge someone (`TASK-390`).
9. D7 retention stays the gate for paid acquisition (`TASK-273`).
