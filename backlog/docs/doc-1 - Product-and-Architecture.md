---
id: doc-1
title: Product and Architecture
type: architecture
created_date: '2026-07-29 11:22'
---

# Moral Torture Machine — Product and Architecture

This document is the architectural source of truth for implementation work.
Product tasks and their delivery state live in `backlog/tasks/`; strategic goals
and validation gates live in `backlog/docs/doc-2`.

## Product boundary

Moral Torture Machine is evolving from a solo ethical-dilemma quiz into a social
comparison game. The core loop is short test -> moral archetype -> challenge a
specific person -> both complete -> comparison -> rematch/share.

During validation, do not build a public feed, comments, direct messages,
followers, or public user-generated content. Invitation and comparison loops
take priority over a generic social graph.

## Runtime architecture

| Layer | Technology | Location |
|---|---|---|
| Web frontend | React 19, Vite, React Router, i18next, Recharts | `frontend/src/` |
| Android | Capacitor 8 wrapper around the shared frontend | `frontend/android/` |
| Backend | FastAPI on AWS Lambda through Mangum | `backend/src/` |
| API | API Gateway HTTP API | `backend/terraform/` |
| Data | DynamoDB in `eu-west-1`, all tables on-demand with a per-table throughput cap (`TASK-368`) | `backend/terraform/` |
| Hosting | S3 and CloudFront | `frontend/terraform/` |
| AI | Groq free tier, called only by the backend | backend integrations |
| Infrastructure | Terraform | `backend/terraform/`, `frontend/terraform/` |

AWS has exactly one production stack. Development and validation are local-only:
never create a parallel dev stack, Terraform workspace, dev bucket, dev API,
dev table, or `/dev` SSM hierarchy.

## Cross-platform contract

- Web and Android share product behavior, translations, analytics schemas, and
  API contracts wherever technically possible.
- Platform-specific code must be isolated behind narrow adapters.
- Every analytics event carries an exact `platform` value for new data (`web` or
  `android`) and the app version where available.
- Historical platform inference remains explicitly labeled `inferred`.
- Before changing the backend in a way that makes the distributed Android APK
  insufficient or incompatible, stop and warn the user before implementation.

## Frontend styling conventions

- `--font-family` (`horrorTheme.css` `:root`) is the single app-wide font
  token - IBM Plex Sans, loaded eagerly in `index.html` via a Google Fonts
  `<link>` (weights 400-700, since every page uses it, unlike the
  lazily-loaded fonts `shareCard.js` used to load only for itself before
  `TASK-238`). Since `TASK-238` replaced the product's original `'Courier
  New', Courier, monospace` (judged unreadable) app-wide - every CSS
  declaration in every screen references `var(--font-family)` rather than
  its own literal font stack, so a future font change is one edit instead of
  another every-file sweep. `shareCard.js`'s canvas "dossier" cards
  (`TASK-233`) use the same family at two weights (700 for the rotated
  headline "stamps", 400 for body/data) instead of the two separate
  typewriter/monospace typefaces (Special Elite + JetBrains Mono) that
  shipped with the original dossier redesign - it waits on the same
  app-wide stylesheet via `document.fonts.load()` rather than injecting a
  second one. `AnalyticsAdminScreen.css`'s `ui-monospace` stack on a raw
  detail-value cell in the internal `/admin/analytics` dashboard is a
  deliberate, separate exception (tabular/raw-data legibility in an
  internal tool, not part of the consumer game experience) and was left
  alone.
- `frontend/src/styles/horrorTheme.css` (color tokens, animations) and
  `frontend/src/styles/shared.css` (layout/typography/button/panel classes:
  `screen-container`, `screen-title`/`screen-title-large`/`screen-subtitle`,
  `card-default`/`card-large`, `btn-primary`/`btn-secondary`/`btn-yes`/`btn-no`,
  `text-box-default`/`text-box-left-align`, `tease-text`, `nav-back-button`,
  `progress-dot`) are the source of truth for how every game mode (Solo
  Evaluation, Party Room, Moral Duel, Daily Moral Crime) looks. A screen's own
  CSS file should only add screen-specific layout (width, margin, spacing) on
  top of a shared class, never redeclare font-family/font-size/color/spacing
  that a shared class already provides - `TASK-214` found and fixed several
  cross-game-mode divergences (Daily Moral Crime alone using `rem` against a
  non-standard 21px root while every other screen uses `px`; the same
  `--text-danger` low-contrast text bug `TASK-102/107`/ADR-044 already fixed
  elsewhere, reintroduced in a newer screen; the dilemma prompt boxed with
  `text-box-default` in three modes but plain text in the fourth; the
  post-answer commentary panel duplicated near-identically across three CSS
  files instead of using one shared class) that trace back to screens not
  reusing what already existed. Before adding a new visual pattern (a text
  panel, a label style, a button variant), check `shared.css` first; if an
  equivalent already exists there or is duplicated 2+ times across screens,
  extend/promote the shared class instead of writing another local one.
- Text colors must use `--text-danger-readable`/`--choice-a-text`/
  `--choice-b-text`, never the raw `--text-danger`/`--choice-a`/`--choice-b`
  border-oriented tokens, which measure below WCAG AA contrast as text color
  (ADR-044, `TASK-102`/`107`/`202`).
- `frontend/src/components/GamebookWaitlist.jsx` (+ `.css`) is the single
  "Classified Dossier: The Gamebook" waitlist widget (email capture, submit
  to `POST /gamebook-waitlist`, per-device already-subscribed flag,
  `gamebook_teaser_viewed`/`gamebook_waitlist_signup` analytics), extracted
  by `TASK-296` from the inline version `TASK-281` first shipped in
  `ResultsScreen`. It takes `variant` (`card` for `ResultsScreen`'s
  full-width end-of-mode box, `banner` for `HomeScreen`'s floating,
  dismissible teaser) and `surface` (an analytics dimension, not a visual
  one) props; a screen that needs this widget renders the component with the
  variant it needs rather than copying the form/fetch/localStorage logic
  again.

## Identity and authentication

- Anonymous play remains available through the first useful result.
- `anonymous_user_id` persists per browser/installation; `session_id` is scoped
  to the current tab/session; native builds also expose an `install_id`.
- Request identity uses `X-Anonymous-User-Id` and `X-Session-Id`.
- Web authentication uses Cognito managed login, authorization code plus PKCE.
  Since `TASK-227`, both Cognito app clients (`web`/`android`) list `COGNITO`
  (native email+password) alongside `Google` in `supported_identity_providers`,
  and the frontend's `/oauth2/authorize` request omits the `identity_provider`
  query param entirely - Cognito's own managed login page then renders the
  email+password form (with its built-in "Sign up" and "Forgot your password?"
  links) and the Google button together on one screen, so the app needs only
  one generic "Sign in" entry point (`AuthButton.jsx`, plus the login CTAs on
  `ResultsScreen`/`ChallengeLandingScreen`/`AccountDeleteScreen`/
  `AnalyticsAdminScreen`) rather than a per-provider button or a custom
  multi-provider chooser. `frontend/src/auth/authClient.js`'s `beginSignIn`/
  `completeSignIn`/`isAuthAvailable` (renamed from their Google-specific
  originals) are fully provider-agnostic; the persisted session's
  `user.provider` is derived from the ID token's `identities` claim
  (federated IdP name, lowercased) or `'email'` when absent (native
  signup), and `auth_started`/`auth_completed`/`auth_logout` analytics use
  that real value instead of a hardcoded `'google'`. Cognito's built-in
  mailer (`email_configuration.email_sending_account = "COGNITO_DEFAULT"`)
  sends the new signup-verification and password-reset emails this
  introduces, capped at 50/day pool-wide; `TASK-240` tracks moving to SES if
  that volume is ever approached. Browser tokens use `sessionStorage`, never
  `localStorage`.
- Android uses a separate public Cognito app client, the system browser, PKCE,
  and the `moraltorturemachine://auth/callback` deep link. Native session and PKCE
  material are encrypted by an AES-GCM key stored in Android Keystore.
- The backend validates JWT signature, issuer, audience, expiry, token use, and
  the `admins` group for both explicit app-client audiences. Analytics access
  has no key fallback.
- Authenticated ownership is keyed by immutable provider subject, never email.
- Public profile IDs and invite tokens are non-enumerable.
- `backend/src/backend_fastapi.py` has two auth dependency shapes: mandatory
  (`require_authenticated_user`, 401 if missing/invalid) and optional
  (`get_optional_user`, returns `None` instead of raising so anonymous
  endpoints stay anonymous). Both call the same `verify_cognito_id_token`.
- The `users` DynamoDB table (`backend/terraform/main.tf`) is keyed by the
  immutable Cognito `sub`, uses on-demand billing (`TASK-368`, see the
  DynamoDB billing note under Product constraints), and has PITR disabled by
  default pending `TASK-89`. `upsert_user_record` idempotently creates/updates
  a user record on every authenticated call (wired into `GET /auth/me`), and
  (`TASK-300.5`/`301`, ADR-142/144) increments the write-time registered-user
  counter (`REGISTERED_USER_COUNT_SENTINEL_SUB`) exactly once, the first time
  a given `sub` gets a `createdAt` (detected via `ReturnValues="UPDATED_OLD"`,
  no extra read) - never on a returning user's repeat call.
- `POST /users/claim-anonymous-data` links an `anonymous_user_id` to the
  authenticated account via a single-table claim-lock item
  (`sub = "anon#<id>"`, conditional `PutItem` on `ownerSub`): idempotent for
  the same account, rejected with 409 for a different one. `_claimed_anonymous_ids`
  (the reverse lookup: given an account, which anonymous ids has it claimed)
  reads `OwnerSubIndex`, a GSI on `ownerSub` (`TASK-301`, ADR-144) - it used
  to be a full-table `Scan`, which was the same architectural bug `TASK-300`
  fixed for the admin dashboard, but reachable from routine, frequently-visited
  pages (`GET /users/me/archetype`, `GET /users/me/duel-stats`) rather than
  an admin-only one. Unlike `analytics_daily_aggregates`, this GSI is
  naturally sharded one partition per account, not a single growing shared
  key.
- `GET /users/export` has schema v3 and uses the account's authoritative
  `anon#<anonymous_user_id>` claim-lock rows to include only that user's
  account, profiles, social participations (including a caller's Daily
  participations), and raw analytics. It never
  exports a counterparty's profile, choices, display name, or derived data.
  `DELETE /users/me` is an idempotent cascade: it removes Cognito, the app
  account, claim locks, profiles, private Daily rows, raw analytics, and any
  Duel/Party object that contains the deleted participant's derived data.
  Daily aggregates remain because they are no longer linkable to a person; a
  Duel challenge is hard-deleted outright, while a Party Room (TASK-199,
  ADR-088) is instead replaced with a minimal `participant_left` tombstone
  (`roomCode`/`status`/a short `expirationTime`, no participant data, votes,
  or derived content) rather than removed outright, so a still-open
  co-participant's client gets a distinct 410 instead of a bare 404 -
  `get_room_or_404` raises that 410 before any caller can read the missing
  fields. Either way no incoherent comparison/derived data survives. The
  public `/delete-account` route reuses the existing Cognito web/Android auth
  flow, and the current client clears local IDs, queued events, challenge
  progress, and cached game state after a successful deletion.
- Accounts and profiles have a twelve-month inactivity policy. A restored
  authenticated session calls `/auth/me`, and authenticated social paths also
  refresh `lastActiveAt`; profile creation/access (including Duel use) refreshes
  `lastAccessedAt` without recreating a row deleted concurrently.
  DynamoDB TTL is enabled for profiles but is asynchronous, so API reads hide
  expired profiles immediately. A daily EventBridge-triggered Lambda applies
  the same cascade to expired accounts, including Cognito deletion, because
  TTL alone cannot safely delete a federated account or related social data.
  Its dedicated IAM role has only lifecycle-table and required Cognito access.
- The `auth_write` burst-guard bucket (`ABUSE_AUTH_WRITE_REQUESTS_PER_MINUTE`,
  default 10/minute) rate-limits `/users/claim-anonymous-data`, `/users/me`,
  and `/auth/me`, independent of the `global`/`ai`/`analytics_ingest` buckets.

## Data and scoring rules

- `GET /get-dilemma` (the app's single most-called endpoint - core gameplay)
  and `_pick_random_dilemma_base_ids` (Party Room's dilemma sampling) read a
  language's dilemma pool via `LanguageIndex`, a GSI on the `dilemmas`
  table's existing `language` attribute (`TASK-302`, ADR-144), through
  `_query_all` so results are always fully paginated. Both used to run a
  single, unpaginated `table.scan(FilterExpression=...)` call - besides the
  unnecessary RCU/latency cost, a DynamoDB `Scan` page caps at roughly 1MB,
  so if the catalog ever grew past that the pool would have silently
  shrunk with no error, not just gotten slower.
- Archetypes and compatibility are deterministic, testable, symmetric where
  applicable, and versioned.
- The moral archetype engine (`backend/src/archetype_engine.py`) assigns one of
  the 14 archetypes defined in `backend/data/archetypes.json` (versioned
  bilingual content: name, description, strength, blind spot, share phrase,
  visual identity) by nearest-centroid Euclidean distance over the six scored
  dimensions (Empathy, Integrity, Responsibility, Justice, Altruism, Honesty).
  It never calls Groq, so it works identically whether or not Groq is
  available. Ties resolve to the lowest archetype id for reproducibility.
  `POST /analyze-results` returns it alongside the AI prose as `archetype`,
  carrying `archetypesVersion` from the content file. Since `TASK-121`, the
  archetype's own name/description are also fed into the Groq prompt (in
  addition to the dimension averages and per-dilemma choices already sent),
  with an instruction that the generated text will render as the
  description directly under the archetype's name on `ResultsScreen` - the
  archetype assignment itself stays entirely independent of Groq either way.
  Since `TASK-239` (user feedback: "a wall of text, poco leggibile"), the
  prompt's own length cap dropped from 170 to 90 words with an added
  instruction to write two short paragraphs separated by a blank line
  instead of one dense block; `ResultsScreen.css`'s `.results-ai-text` uses
  `white-space: pre-line` so that blank line actually renders as a visual
  gap (the prompt change alone would have kept collapsing into one block
  inside a plain `<p>`) plus a `48ch` reading-measure cap instead of
  stretching the full card width.
- A profile stores the `archetypeId` and `archetypesVersion` matched when it
  was created, but profile and Duel reads deliberately recompute the
  archetype from its stored dimension averages using the *current* catalog.
  Per `TASK-25.1` / ADR-072, a catalog version that changes centroids
  intentionally reclassifies existing profiles on their next read; the
  stored version is historical attribution, not a display-freeze key.
- Because the Lambda deployment package (`.github/workflows/deploy.yml`) copies
  `backend/src/backend_fastapi.py`, `backend/src/archetype_engine.py`,
  `backend/data/archetypes.json`, and the versioned Daily deck
  `backend/data/daily_moral_crime_v1.json` as flat siblings (no subfolders), the import
  in `backend_fastapi.py` and the data-path lookup in `archetype_engine.py`
  both try the flat Lambda layout first and fall back to the repository's
  `backend/src/` + `backend/data/` layout, so the same code runs unmodified
  locally, in tests, and deployed.
- **Moral Duel** (`TASK-28`/`34`-`40`) adds three tables, all on-demand
  since `TASK-368` (provisioned 1/1 before): `moral_profiles` (shareable profile, PK
  `publicId` — a `secrets.token_urlsafe(16)` token, GSI `OwnerIndex` on
  `ownerAnonymousUserId`+`createdAt` to find the caller's latest profile, TTL
  on `expirationTime` plus API enforcement after 12 months of inactivity),
  `challenges` (PK `challengeToken`, same token scheme, TTL on
  `expirationTime` so an abandoned challenge expires), and
  `challenge_participants` (PK `challengeToken`, SK `role` = `creator`|
  `invitee`). A profile stores its `dilemmaBaseIds` (the language-neutral IDs
  shared across `dilemmas_en.json`/`dilemmas_it.json`, per
  `scripts/populate_dynamodb_multilang.py`'s `{baseId}-{lang}` composite key)
  so a Duel invitee can be served the exact same dilemmas in their own
  language via `GET /dilemmas/by-ids`.
- The Duel API (`POST /profiles`, `GET /profiles/{publicId}`,
  `POST /challenges`, `GET /challenges/{token}`, `POST .../join`,
  `POST .../submit`, `GET .../compare`, `POST .../rematch`,
  `POST .../revoke`) only requires the base `X-Anonymous-User-Id` identity for
  a caller's *first* Duel interaction; `require_authenticated_for_repeat_duel`
  (`TASK-136`) additionally requires a Cognito bearer token from the second
  one on for `create_challenge`/`join_challenge`, and for `rematch_challenge`,
  except for a guest whose only Duel is the one just finished: they get one
  link of their own without an account (`TASK-403`, `ADR-176`). "First interaction" is detected by
  `_has_prior_profile`, a bounded `Limit=5` query against the existing
  `moral_profiles` `OwnerIndex` GSI (no new table/index, no Scan) checking
  whether the caller already owns a profile besides the one just used for the
  current action - a profile is only ever created by "challenge a friend" or
  by an invitee's submit, so owning any other one means this is not the
  caller's first Duel interaction. An unmet gate raises `401` with
  `detail: "login_required"`, which the frontend (`ResultsScreen.jsx`,
  `ChallengeLandingScreen.jsx`, `ChallengeCompareScreen.jsx`) renders as a
  dedicated login CTA instead of a generic error, never a hard crash. Every
  state transition is still validated (`ensure_challenge_is_actionable`) and
  idempotent at the DynamoDB level via `ConditionExpression`, not just an
  application-level check: a repeated join by the same invitee is a no-op, a
  second distinct invitee gets 409 unless the caller asks for the group flow
  (next bullet), and a second submit is rejected because `submittedAt`
  already exists. The opponent's dimension averages and
  archetype are never returned before the challenge reaches `completed`; the
  pre-unlock `open_challenge` response is a teaser (archetype name/visual/
  share phrase only).
- **One Duel link, many guests** (`TASK-391`, `ADR-170`, 2026-12-18): with
  `POST /challenges/{token}/join?group=true` every guest after the first gets
  a *sibling* challenge (same creator, dilemmas, language and expiry), so each
  pair still owns one token and every other endpoint is unchanged. The
  response's `challengeToken` is the one to play; callers must not assume it
  equals the link's. The sibling token is an HMAC of the guest's anonymous ID
  keyed by the link token (idempotent, not enumerable); siblings and their
  participant rows carry `groupToken`. Cap: 50 guests per link
  (`GROUP_DUEL_MAX_GUESTS`); `groupGuestCount` on the link's challenge counts
  the siblings. Each finished guest adds one `guest#<token>` row (dimension
  averages, no identity, same TTL) under the link's token in
  `challenge_participants`; `GET .../compare` builds `group` from those rows
  (list for the creator, rank and total for a guest, nothing for a spectator)
  and returns `shareToken` to the creator only. `open_challenge` adds `canJoin`
  and `yourChallengeToken`. Account deletion removes the result row with the
  challenge. Calls without `group=true` (Android up to 1.14.0) still get 409.
- `backend/src/compatibility_engine.py` computes Duel compatibility from two
  participants' dimension averages by per-dimension distance, with no AI and
  no dependency on which dilemmas were used. `compute_compatibility(A, B)`
  always equals `compute_compatibility(B, A)` (only the `a`/`b` per-dimension
  labels swap); `COMPATIBILITY_VERSION` is returned in every comparison.
- `GET /challenges/{token}/compare` additionally returns a `pairInsight`
  (`TASK-135`) - one short AI-enriched sentence about what the specific
  archetype pairing means - only when `get_optional_user` resolves a caller
  (`pairInsightUnlocked: true`); an anonymous caller still gets the full
  aggregate comparison above for free, just not this one extra sentence. This
  is the concrete, contextual login incentive for `TASK-14`, replacing an
  earlier "save your result" framing. Generated once via
  `_generate_duel_pair_insight` and cached on the `challenges` record
  (`pairInsight` field, `attribute_not_exists` conditional write, same
  never-regenerate-per-view pattern as the Party Room group verdict) with a
  deterministic `_fallback_duel_pair_insight` when Groq is unavailable. The
  prompt receives only archetype names and aggregate percentages
  (`overallAgreementPct`, `mostAlignedDimension`, `mostDivergentDimension`) -
  never raw per-dilemma answers/choices, which `TASK-39` already decided
  never to expose even to the two participants themselves.
- AI can enrich presentation but cannot determine scores or core outcomes.
- Generated AI output is persisted and reused; every core flow has a
  deterministic fallback when Groq is unavailable.
- Profiles are private/unlisted by default. Public APIs never expose emails,
  answer details, private IDs, tokens, or other private attributes.
- Ephemeral records use TTL.
- DynamoDB billing (`TASK-368`, ADR-157, user decision 2026-09-30): every
  application table is `PAY_PER_REQUEST`. Provisioned capacity inside the
  25/25 Free Tier was free but capped throughput per table (Party Room
  topped out around 4-6 concurrent rooms at 5/5), and the gamebook launch
  makes spikes likely. This is a recorded Free Tier exception: at September
  2026 volume the seven formerly provisioned tables cost about USD 0.01 per
  month. The seven carry an `on_demand_throughput` cap (1000 read / 200
  write request units per second, `local.on_demand_max_*` in `main.tf`) as a
  per-hour cost bound, with the account-wide 2 USD budget and kill switch
  (`TASK-380`, job-radar `infra/guardrail.tf`) as the second guardrail. Kill switch: switch a table back to `PROVISIONED` with
  explicit capacities. A new table should default to on-demand with the same
  cap unless measured traffic justifies something else.
- **Daily Moral Crime** (`TASK-42`/`43`/`44`, ADR-085) is one existing,
  versioned EN-catalog dilemma shared globally at a documented 09:00 UTC
  rollover. `GET /daily-moral-crime` returns the two choices but never the
  aggregate until the caller's existing `X-Anonymous-User-Id` has voted;
  `POST /daily-moral-crime/vote` receives the displayed `dayKey` so a tab
  crossing the rollover cannot vote for the wrong dilemma. A DynamoDB
  transaction conditionally creates the private participant row and increments
  the aggregate row together; an idempotent retry returns the original choice
  without incrementing again. `daily_moral_crime_votes` and its
  `AnonymousUserIndex` are on-demand since `TASK-368` (5/5, then 2/2 in
  `TASK-365`, provisioned before). Both rows expire after
  90 days; only the participant rows carry an anonymous id, are queried for
  export/deletion, and are never exposed by the public API. The first release
  has no archetype impact, streak, push, friend graph, or direct Daily Duel;
  its post-vote `Ask the Audience` link is the public `/daily` route with
  non-identifying UTM attribution and does not disclose the sender's answer.
- **Party Room** (`TASK-46`/`47`, ADR-050/051) is the same-room live variant:
  `party_rooms` (PK `roomCode`, a short 6-character human-shareable code, not
  a long opaque token like Duel's, since it is read aloud/typed/QR-scanned by
  people together in person and the room expires in hours) and
  `party_participants` (PK `roomCode`, SK `participantId` = the caller's
  existing `anonymous_user_id`; people can join until the last vote closes,
  `ADR-182`; with per-round votes in a nested map, both
  with a 6h TTL; provisioned 1/1, then 5/5 after `TASK-191`, on-demand since
  `TASK-368`). There is no WebSocket. Every `GET`/`POST`
  first runs `_advance_party_room_if_due`, which moves `lobby -> question ->
  reveal -> question... -> completed` via a conditional DynamoDB update so
  concurrent pollers never double-advance. `participant_left` (TASK-199,
  ADR-088) is a separate terminal tombstone state reachable only through the
  account-deletion cascade, never through this state machine; `get_room_or_404`
  raises a 410 for it before any of the normal states' field reads run. Since
  `TASK-123`/ADR-057 there is
  no visible timer driving this: voting ends only once everyone has voted,
  and the reveal phase ends only via the host-only `POST
  /party-rooms/{code}/advance` (mirroring the lobby's host-only `start`) -
  the stored deadline is purely a long safety-net timeout for an abandoned
  room, never surfaced as a countdown. `GET /party-rooms/{code}` never
  returns another participant's raw `anonymous_user_id`, only `isCaller` on
  the caller's own entry. `backend/src/party_awards.py` (`TASK-48`/`123`,
  ADR-052/057) computes five group awards once the room is `completed` -
  closest pair, moral minority, and its inverse "most aligned with the
  group" reuse `compatibility_engine.compute_compatibility` over
  participant-index keys (both minority and most-aligned need 3+
  participants and are `null` otherwise, never fabricated); "the contrarian"
  counts how often each participant picked a round's minority option; and
  most-controversial-dilemma picks the round with the closest first/second
  split. A one-line AI group verdict (`_generate_party_group_verdict`,
  archetype names only, never participant names) is generated once and
  cached on the room record, with a deterministic no-AI fallback. Since
  `TASK-210`, `GET /party-rooms/{code}` also returns `groupArchetype` for a
  completed room: the mean of every participant's own `participant_averages_by_index`
  entry (via `compute_dimension_averages`) fed through the same deterministic,
  versioned `assign_archetype()` used for each individual - pure arithmetic
  reusing the existing engine, no new Groq call, no caching needed (unlike
  `groupVerdict`, recomputing it costs nothing). `shareCard.js`'s
  `sharePartyRecapCard`/`generatePartyRecapCardDataUrl` lead the recap card
  with the group archetype's emoji/name and use its color as the card's
  accent, falling back to the plain red accent when a room predates it.
  The final screen's sequenced reveal (`TASK-123`) inserts a `groupArchetype`
  stage between the individual-archetypes list and the AI verdict. Since
  `TASK-209`, that same stage sequence (`PartyRoomScreen.jsx`, `room.status
  === 'completed'`) renders as full-bleed "stories"-style slides with a
  segmented progress bar (`.party-recap-sticky-title` pins the "[ THE
  MACHINE'S VERDICT ]" heading to the top of the screen while a tall slide
  scrolls) and a CSS slide-in transition on every stage change. Advancement
  was originally a tap zone on the slide itself (right side forward, left
  side back); the user found that unintuitive on 2026-09-04 and it was
  replaced with explicit Back/Next buttons at the bottom (`advanceStage`,
  Back disabled at the first stage, Next hidden on the final `actions`
  stage since that stage's own Rematch/Share/Home buttons follow) - still
  inherits `TASK-123`'s no-timer/no-auto-advance constraint either way, just
  reskins the same underlying stage data.
  Since `TASK-211`, `_party_room_participant_summary()` additionally attaches
  `averages` (the caller's own six dimension averages) and `personalVerdict`
  to a completed room's participant entry, but strictly only when that entry
  `isCaller` - never on any other participant's entry, checked both by a
  dedicated backend test and by the summary function's own second internal
  guard. `personalVerdict` is a one-sentence, second-person AI verdict from a
  new `_generate_party_personal_verdict`, generated once and cached on that
  participant's own `party_participants` row (`attribute_not_exists`
  conditional write, same never-regenerate pattern as `groupVerdict`); its
  prompt receives only the caller's already-assigned archetype and their six
  dimension averages, never raw per-dilemma answers (`TASK-39`). The final
  screen adds a `yours` stage (visible only to its own owner, since the data
  simply is not present in anyone else's `participants` entry) with a
  6-dimension Recharts `RadarChart` - the same `subject`/`value` shape and
  `domain={[0, 1]}` convention as the Solo Evaluation results radar, just fed
  from the party session's averages - followed by the personal verdict text.
  A load-tested tuning of the polling rate limit and the abandoned-room
  safety-net timeout is deliberately deferred to `TASK-49`.
- **Push notifications** (`TASK-274`) add one shared `push_subscriptions`
  table (PK `anonymousUserId`, SK `subscriptionId` - a sha256 of the
  device's own endpoint/token, so re-subscribing the same device overwrites
  its row instead of accumulating duplicates), `PAY_PER_REQUEST` billing
  since `TASK-282` (real traffic is near zero - `send_push_notification` has
  no real caller yet - so switching off provisioned costs effectively
  nothing while returning its 1/1 RCU/WCU to the account's Free Tier
  headroom), `deletion_protection_enabled` like `users`/`moral_profiles`
  (real opt-in state, not disposable), and a `channel` field
  (`web_push`|`fcm`) so both delivery mechanisms share one table instead of
  two. `POST /push/subscribe`/`/push/unsubscribe` are anonymous-first like
  every other endpoint; `GET /push/vapid-public-key` is unauthenticated
  (the VAPID public key is not identity-scoped, safe to expose to anyone).
  `send_push_notification(request, anonymous_user_id, title, body, data)` is
  the one generic entry point every future transactional trigger calls
  (e.g. a Duel opponent answering) - it fans out to every device an identity
  registered, auto-prunes a subscription the push service reports as dead
  (410/404/`UNREGISTERED`), and is deliberately not wired to any endpoint
  yet (no scheduler/broadcast path exists on purpose; `TASK-275`/`TASK-45`
  are the first real callers). Web Push (RFC 8291/8292) uses `py-vapid` +
  `http-ece` directly rather than the `pywebpush` wrapper, which forces an
  unconditional `aiohttp` dependency (plus its own
  multidict/yarl/frozenlist/attrs/aiosignal tree) into the Lambda package
  just for a synchronous HTTP POST `requests` already does; both `py-vapid`
  and `http-ece` need only `cryptography`, already present via
  `PyJWT[crypto]`. FCM likewise uses the direct HTTP v1 API (a service-account
  JWT signed with the existing PyJWT/cryptography dependency, exchanged for
  an OAuth2 bearer token) instead of the much heavier `firebase-admin` SDK.
  No Firebase project exists in this stack yet - `FCM_SERVICE_ACCOUNT_SSM_NAME`
  is deliberately left empty, and `get_fcm_service_account()` raises a clear
  503 rather than silently no-op-ing until `TASK-45` (native Android push)
  creates one; a send attempt against an unconfigured channel degrades to a
  failed delivery for that one device, never a 500 for the caller. The VAPID
  private key follows the same out-of-band SSM pattern as `groq_api_key`
  (Terraform placeholder + `ignore_changes`, the real value set by a
  `deploy.yml` step via `aws ssm put-parameter` before `terraform apply`,
  conditioned on the `VAPID_PRIVATE_KEY` secret actually existing).
  `push_subscribed`/`push_unsubscribed`/`push_delivery_succeeded`/
  `push_delivery_failed` are tracked server-side via the existing
  `_track_duel_event` helper (same legacy `analytics_table` every other
  server-initiated event already uses); `open`/`click` are inherently
  client-only (a service worker's own `notificationclick`) and are `TASK-275`
  /`TASK-45`'s to add, not this table's concern.
- **Web Push (browser)** (`TASK-275`) is the first real caller of
  `send_push_notification`. `frontend/public/sw.js` (served at `/sw.js`, no
  fetch handler or cache by design) shows the notification and, on click,
  focuses or opens a same-origin URL from the payload. `utils/webPush.js`
  subscribes/unsubscribes against the TASK-274 endpoints and reports
  "unsupported" inside the Capacitor app and on iOS Safari outside the Home
  Screen, so those users never see a prompt that cannot work (native Android
  push stays `TASK-45`). `components/PushOptIn.jsx` has two variants: the
  one-time `prompt` under the share link right after a creator makes a
  challenge (a declined prompt stays quiet for 7 days via `localStorage`),
  and the `setting` row on `/account`, which is the persistent opt-out. The
  single trigger is `_notify_duel_creator_completed`, called at the end of
  `submit_challenge`: the creator answers first, so the news is the
  *invitee* finishing. It is best-effort (any failure is logged, never fails
  the submit) and a creator who never opted in costs one Query. The payload
  link is `/challenge/{token}/compare?utm_source=push&...`, which is also how
  the click is measured: `ChallengeCompareScreen` sends
  `push_notification_opened` when it sees `utm_source=push`. Delivery events
  are attributed to the *recipient* (`_track_duel_event` takes
  `recipient_anonymous_user_id`/`recipient_platform`; platform is `web` for
  `web_push`, `android` for `fcm`), so `PUSH_ANALYTICS_STAGES` (prompt shown
  -> subscribed -> delivered -> opened) is a real per-person funnel, written
  to the same write-time aggregates as Party/Duel (`pushStage`/`pushAction`
  Sets) and shown as the "Duel notifications" card on the Moral Duel tab of
  `/admin/analytics`.
- **Notification topics and the Daily push** (`TASK-375`/`376`/`377`). A
  registration now carries a string set `topics` (`duel`, `daily`); a row
  without one is a pre-topics row and means `{duel}`. Subscribing adds a topic
  (`ADD`, never a replace) and unsubscribing with a topic removes only it,
  deleting the row when the last goes; `POST /push/status` reports a browser's
  topics (and refreshes its `utcOffsetMinutes`), `POST /push/opened` resets the
  ignored counter. `send_push_notification(..., topic=)` delivers through
  `_deliver_push_to_subscription`, which skips devices not following the topic
  and switches a topic off after `PUSH_AUTO_SILENCE_AFTER` (3) unopened sends in
  a row (`unopened_<topic>` counter on the row, reset by an open or, for the
  Daily, a vote). Three notification kinds exist: `duel_completed` and
  `duel_rematch` (event-driven, topic `duel`; the rematch goes to the *other*
  participant) and `daily_digest` (topic `daily`). The digest is a separate
  Lambda (`push-digest`, own least-privilege role) invoked hourly by an
  EventBridge Scheduler schedule: a device is notified once per Daily window, at
  the first run after the 09:00 UTC release in which its local hour is 9-21
  (from the UTC offset it reported), the window's day key (`lastDailyDayKey`)
  being claimed on the row *before* sending so a repeated run cannot double-send.
  The text is the real verdict ("You sided with the 62%") only when the person
  voted in the previous window and at least 5 people did; otherwise it only says
  the case is up; someone who already voted today is skipped. Delivery events
  (`PUSH_SERVER_EVENTS`) carry the recipient's identity for the funnel but are
  excluded from every activity measure (`serverInitiated` flag, both the Scan
  and write-time paths), otherwise a push would raise D1/D7 by itself.
  `pushNotifications.byTrigger` splits delivered/opened per kind. The Daily
  prompt's wording is an A/B/C test (`TASK-378`, `pushDailyPromptCopy` in
  `COPY_EXPERIMENTS`: `push_prompt_shown` with a `variant` -> `push_subscribed`);
  no other prompt sends a variant.
- **Gamebook waitlist** (`TASK-281`) is a physical-gamebook demand-validation
  smoke test: a "Classified Dossier: The Gamebook" box on `ResultsScreen`,
  rendered under the archetype section once `archetype` is set, with an email
  field and an "Notify Me / Early Access" CTA. `POST /gamebook-waitlist`
  (anonymous-first like every other endpoint) upserts one `gamebook_waitlist`
  row keyed by the lowercased/trimmed email itself (not `anonymousUserId` -
  the point is deduplicating the same person's email across devices/runs,
  not one row per device), storing `anonymousUserId` and `createdAt` for
  context; a repeat signup is an idempotent overwrite, not an error.
  `gamebook_teaser_viewed` fires client-side once the box renders;
  `gamebook_waitlist_signup` is tracked server-side via `_track_duel_event`
  on a successful `put_item`, mirroring `push_subscribed`'s pattern rather
  than also firing a client-side duplicate. The frontend additionally
  remembers a successful signup in `localStorage`
  (`mtm_gamebook_waitlist_subscribed`) so the box shows the confirmation
  state instead of the form again on a later visit from the same
  device/browser - the same disposable per-device convenience flag pattern
  as `TutorialScreen`'s `tutorial_completed_${mode}`, not identity state.
  `gamebook_waitlist` has `deletion_protection_enabled` (real opt-in state,
  like `users`/`moral_profiles`/`push_subscriptions`), and deliberately has
  no TTL - a waitlist signup must survive until the smoke test concludes,
  not expire like disposable device/error data. Like `push_subscriptions`,
  this table is *not* wired into `_collect_account_data`/the
  account-deletion cascade or the retention-sweep scan (`TASK-284` tracks
  deciding that question for both tables together, not just this new one).

- **`book/` (`TASK-287`/`TASK-291`/`TASK-292`/`TASK-293`/`TASK-294`/`TASK-295`/`TASK-297`/`TASK-298`/`TASK-299`)** is a standalone
  local Typst print pipeline for the physical gamebook's "Case File"
  content, living at the repo root alongside `frontend`/`backend`/`backlog`
  - not part of the shipped web/native app, not wired into
  `pnpm build:prod`, CI/CD (`.github/workflows/`), or Terraform. It exists
  to let content/layout iteration happen at zero cost while
  `gamebook_waitlist` demand is still being measured; it is tooling, not a
  production or Kickstarter commitment. `typst/kdp.typ` (named `typst/`,
  not `build/`, so it isn't swept up by the root `.gitignore`'s generic
  `build/` rule meant for compiled output elsewhere) encodes Amazon KDP's
  paperback interior geometry (6x9in trim, 0.125in bleed only on the
  outer/top/bottom edges, margins scaling with page count 24-828) verified
  against KDP's published help pages, not memory - re-check it before a
  real print run in case Amazon's numbers moved.

  Each chapter is a **Case File**: ten dilemmas sharing one theme, opened
  by two QR codes printed side by side, not one - "Solo Verdict" (a
  single-player Evaluation session with those ten dilemmas) and "Convene
  Tribunal" (a Party Room with the same ten, for a table of people; one
  narrator reads each Exhibit aloud and turns the page, everyone else
  follows on their own phone). Both codes open the *same* ten dilemmas.
  Ten is a book-specific choice (`TASK-291`'s 2026-09-23 follow-up,
  superseding the original five); it needed no Party Room backend-constant
  change since it already fits the existing `PARTY_ROOM_MIN_DILEMMAS`/
  `PARTY_ROOM_MAX_DILEMMAS` (3-12) range - `PARTY_ROOM_DEFAULT_DILEMMAS`
  itself stays `5` for ordinary, non-book rooms.
  `book/chapters/registry.json` is the single source of truth for the
  book's own per-chapter content (title, theme intro, stamp text, solo/party
  QR slugs, the ten real dilemma `_id`s) - a chapter file is just
  `#chapter-page(key: "c1") <chapter-c1>`; `typst/template.typ`'s
  `chapter-page(key:)` reads that entry, and its `find-dilemma(id)` reads
  `backend/data/dilemmas_en.json` at compile time via Typst's `json()` -
  chapters reference real dilemma `_id`s, never retyped text, so the book
  and the app's live content can't drift apart. `registry.json` is also now
  the single hand-edited source for `backend/data/gamebook_chapters.json`
  (the backend's own deployed copy of just the slugs/dilemma-id-order shape,
  `TASK-291`) - `qr/generate_qr.py`'s `sync_gamebook_chapters()`
  regenerates that file from `registry.json` on every run, since `book/`
  itself is never deployed (see below) and the backend cannot read
  `registry.json` directly at runtime.
  `qr/generate_qr.py` reads the registry and (re)generates every chapter's
  QR pair plus any fixed non-chapter slugs (`EXTRA_SLUGS`, e.g. the
  closing page's `closing`) in one run; generated PNGs and the compiled
  PDF output are gitignored, regenerated from source on demand. Fonts are
  deliberately Typst's bundled OFL fonts (Libertinus Serif, DejaVu Sans
  Mono) rather than a Windows-supplied commercial font, since KDP requires
  every embedded font to allow commercial embedding. `main.typ` assembles
  a full-bleed title page, a table of contents (page numbers resolved via
  each chapter's Typst label + `counter(page).at(...)`, not hardcoded),
  instructions, every chapter, and a closing "Case Closed" page (a
  "Subject #___" fill-in plus a QR framed as returning to compare your
  record against whoever you shared the dossier with - the one page that
  explicitly reconnects the physical object to the app's compare/share
  loop) into one book PDF, and sets the compiled PDF's `title`/`author`
  metadata. Every page shows a centered page number except the title page
  (suppressed - its background is full-bleed black, and a default footer
  would be invisible against it). Each `exhibit(...)` block uses
  `breakable: false` so a dilemma's question and answers can't split
  across a page break. See `book/README.md` for the build commands.

  `book/catalog/` (`TASK-314`/`TASK-370`, 2026-09-30) holds the editorial
  selection of the book's 100 dilemmas: `plan.json` (the chapter map, single
  source of truth), `build-selection.mjs` + `selection.typ` (review PDF at
  `book/out/selection-100.pdf`, gitignored), `pool-metrics.mjs` (read-only
  bias metrics for any dilemma file), `selection.md` (audit of the 115
  existing dilemmas) and `bias-analysis.md`. Chapters are now grouped by
  **genre**, not by theme (`ADR-159`): two everyday, society, technology,
  medicine, work, power and war, philosophy, and two history chapters of
  real closed events. This supersedes "ten dilemmas sharing one theme"
  above for chapters 3-10; chapters 1-2 keep their built content. The
  dilemma pool's answer order is counterbalanced (the socially desirable
  answer is first in about half of the dilemmas) and scores are rebalanced
  so neither answer is globally "better"; do not reintroduce a systematic
  first-answer-is-the-good-one pattern in new dilemmas.

  Interior is confirmed black & white for KDP - which still halftones
  grays/solid fills correctly, not just pure 1-bit - so `typst/template.typ`
  leans on reversed (white-on-black) panels for its visual system:
  `bleed-band(...)` (a true edge-to-edge reversed header, used for the
  chapter header and, full-page, for the title page via
  `full-bleed-page(...)`), `evidence-tag(...)` (a bordered QR card),
  `exhibit(...)` (a reversed "EXHIBIT N" tag with a left margin rule per
  dilemma), `stamp(...)` (a small rotated bordered accent, varying per
  chapter via the registry's `stamp` field), and `lede(...)` (an enlarged,
  bolded first letter on each chapter's theme intro - a lightweight raised
  initial, not a true multi-line wrap-around drop cap, which Typst has no
  built-in primitive for). Bleed art (`bleed-band`/`full-bleed-page`) is
  drawn via Typst's `page(background: ...)`, verified empirically to lay
  out against the *full physical page* regardless of body margins -
  superseding `TASK-293`'s earlier caution that true bleed needed
  recto/verso-aware placement under this book's mirrored (`binding: left`)
  margins: that concern only applies to art that's deliberately asymmetric
  (bleeding one side but not the mirrored side), not to a symmetric
  full-width/full-page graphic, which KDP's uniform-per-book physical page
  size renders correctly on every page regardless of odd/even. The one
  real subtlety was reserving space for a *repeating* band across a
  chapter's later pages: that has to live in the actual top margin
  (`kdp-page`'s `extra-top` parameter), not a one-time `v()` spacer in the
  content flow, which is consumed once and left page 2+ of a multi-page
  chapter colliding with the band on first attempt - fixed before this
  shipped, not left half-working.

  Each dilemma (registry entry now `{id, title}`, not a bare id -
  `dilemmas_en.json` has no title field, so a dilemma's page title is
  book-only content) gets its own page via `chapter-page`'s
  `pagebreak()`-before-each loop and `exhibit-page(...)`:
  `image-placeholder(...)` (a bordered box with viewfinder-style corner
  brackets standing in for artwork that doesn't exist yet) and
  `answer-buttons(...)` (two square-cornered bordered boxes side by side,
  reproducing the actual shape of the app's `.btn-yes`/`.btn-no` -
  `frontend/src/styles/shared.css`: `flex: 1`, `border-radius: 0`, a 2px
  border, `gap: 10px` - not their color, since this interior is black &
  white). Each answer box is a `grid.cell(stroke: ...)`, not a `box` with
  `height: 100%` - the latter was tried first for making both boxes match
  the taller answer's height and instead resolved its percentage against
  the page's available height in that auto-sized flow position, inflating
  the book from 16 to 26 pages; `grid.cell` strokes the cell's actual
  allocated area, which the grid already sizes to the row's tallest
  content, so both boxes stay equal height. The answer text itself is
  plain bold body text, no tag above it - a pencil-handwriting font
  (Shadows Into Light, `TASK-297`) and an `A`/`B` tag were tried and
  rejected on sight (`TASK-299`); `book/fonts/` and every `--font-path`
  reference were removed along with it, so compiling no longer needs that
  flag.

  `typst/colophon.typ` (edition/copyright/an honest ISBN placeholder - no
  real one exists until an actual print run) sits right after the title
  page, a standard book convention this dossier didn't have before. The
  title page also carries the "Subject #___" fill-in the closing page
  already had, so a reader claims the copy at the front, not only the
  back. `page-footer(...)` (`template.typ`) takes an optional `label:` -
  `chapter-page` passes its chapter's title so every chapter page's footer
  reads "<TITLE> --- N ---" instead of a bare number, letting a reader
  flipping mid-book tell which Case File they're in; front/back-matter
  pages call it with no label.

  **`TASK-291` implemented:** the printed QR codes are now functional. The
  backend's canonical mapping is `backend/data/gamebook_chapters.json`
  (`{chapterKey: {number, soloSlug, partySlug, dilemmaBaseIds}}`), loaded
  once and cached by `_load_gamebook_chapters()`
  (`backend_fastapi.py`, same lazy-load-and-validate pattern as
  `_load_daily_moral_crime_catalog()`), and resolved by
  `_resolve_gamebook_slug(slug)`. `GET /book/chapters/{slug}` is the QR's
  landing endpoint: it resolves a slug to `{chapterKey, mode, dilemmaBaseIds}`
  with no auth required (anonymous-first, like every other core read).
  `CreatePartyRoomRequest` gained an optional `chapterSlug`; when present,
  `create_party_room` resolves it via the same function, rejects a solo
  slug with 400 and an unknown slug with 404, and uses the chapter's fixed,
  ordered `dilemmaBaseIds` directly (storing `chapterKey` on the room item)
  instead of calling `_pick_random_dilemma_base_ids` - `dilemmaCount` is
  ignored whenever `chapterSlug` is set, and ordinary random room creation
  is completely untouched when it's absent. Solo Evaluation gained no new
  backend endpoint: the frontend fetches the resolved dilemma ids' actual
  content via the existing `/dilemmas/by-ids` (the same endpoint a Duel
  invitee already uses), a deliberate reuse rather than a second dilemma-set
  boot path. `frontend/src/screens/BookChapterEntryScreen.jsx` (route
  `/book/:slug`) is the QR's actual landing page: it calls
  `GET /book/chapters/:slug`, and for `mode: "party"` redirects to
  `/party?chapterSlug=<slug>` (`PartyRoomHomeScreen` reads that query param,
  forces the create-only form, hides the join tab, and threads `chapterSlug`
  into its existing `POST /party-rooms` call - no new party-creation UI was
  built); for `mode: "solo"` it fetches the dilemmas by id and plays them
  through a fixed-order answering flow modeled on
  `ChallengeLandingScreen.jsx`'s existing pattern (reusing its CSS file
  directly), ending at `/results` with the same `{answers,
  dilemmasWithChoices}` route-state contract `EvaluationDilemmasScreen.jsx`
  already uses, plus `chapterKey` - which `ResultsScreen.jsx`'s
  `result_viewed` analytics event now reads to report `mode: "book_chapter"`
  instead of `"evaluation"` for these sessions, so a 10-dilemma book session
  can't silently blend into the standard 5-dilemma test's activation-funnel
  numbers. `.github/workflows/deploy.yml`'s Lambda package step now also
  copies `data/gamebook_chapters.json`, the same way it already does for
  `daily_moral_crime_v1.json`. Backend test coverage:
  `backend/tests/test_party_room.py`'s `GamebookChapterTestCase`, including
  AC#4's exact requirement (`c1-solo` and `c1-party` resolve to the
  identical ordered id list).

  **`TASK-311` implemented:** in book mode the dilemma's prose is already
  printed on the page, so the app only shows the two answer options, not
  the dilemma text - `BookChapterEntryScreen.jsx` never renders
  `currentDilemma.dilemma` at all. `PartyRoomScreen.jsx` conditionally
  suppresses `room.currentDilemma.dilemma` in both the `question` and
  `reveal` phases, gated on `room.chapterKey` being present, so ordinary
  (non-book) Party Rooms are completely unaffected. `get_party_room`'s
  response gained `chapterKey` (mirrored from the room item, `null` for
  ordinary rooms) specifically so the frontend can make that distinction
  without guessing. Test coverage:
  `test_get_party_room_exposes_chapter_key_for_the_frontend_to_hide_dilemma_text`
  and `test_get_party_room_has_no_chapter_key_for_an_ordinary_room`.

  This repurposes an existing, three-times-duplicated "fixed ordered
  dilemma sequence" UI pattern (`EvaluationDilemmasScreen`,
  `ChallengeLandingScreen`, now `BookChapterEntryScreen`) rather than
  extracting a shared component - flagged as `TASK-310` (To Do, low) per
  the reuse-over-duplicate rule, deliberately not done inside this task
  since the other two are stable, experiment-instrumented production
  screens a speculative refactor could regress for no functional gain here.

  Adding this table initially brought the account's total `PROVISIONED`
  DynamoDB capacity to exactly 25/25 RCU and 25/25 WCU - the entire shared
  Free Tier, with zero headroom left for the next provisioned table or GSI.
  `TASK-282` resolved this the same day by switching `gamebook_waitlist`,
  `push_subscriptions`, and `ops_error_alerts` (the three lowest-traffic
  provisioned tables, each already 1/1 RCU/WCU, none carrying a documented
  reason to stay provisioned) to `PAY_PER_REQUEST`: on-demand mode has no
  free-tier allowance for request units (confirmed on AWS's current pricing
  page - it bills from the first request, unlike provisioned's always-free
  25/25 RCU-WCU), but at these three tables' near-zero real volume the
  actual bill rounds to a fraction of a cent per month either way, and
  freeing their combined 3/3 RCU-WCU restores real headroom for the next
  table. `party_rooms`/`party_participants` and `daily_moral_crime_votes`
  were deliberately left provisioned - `ADR-118` already measured their real
  polling-driven read cost and chose provisioned capacity for that specific
  reason, so switching them needs the same kind of measurement first, not
  this task's blanket reasoning. `users`/`moral_profiles`/`challenges`/
  `challenge_participants` were also left provisioned since the account is
  still within the Free Tier for them (22/25 RCU-WCU after this change) and
  they carry real, growing traffic rather than near-zero traffic.
- **DynamoDB tag-value CI guard** (`TASK-276`, `ADR-127`) -
  `backend/scripts/check_dynamodb_tag_values.py` parses every
  `aws_dynamodb_table` resource in `backend/terraform/main.tf` and rejects
  any literal string tag value containing a character outside DynamoDB's
  actual `CreateTable`/`UpdateTable` allowed set (letters, digits,
  whitespace, `+ - = . _ : /`) - stricter than `terraform validate` (HCL
  syntax only) or the generic AWS Resource Groups Tagging API, which is why
  a parenthetical or comma in a `Purpose`/`Name` tag has broken `terraform
  apply` in production five separate times (`ADR-055`, `TASK-137`,
  `TASK-206`, `TASK-274`, `TASK-281`/`282`) before this guard existed. Runs
  as a dedicated step in `deploy.yml`'s `Backend Lint & Test` job, which
  gates `Deploy Backend` via `needs:` and needs no AWS credentials - so a
  bad tag now fails in seconds, before the Lambda package is even built,
  instead of mid-`apply` after SSM/Lambda steps already ran.

## Analytics contract

- Client analytics is buffered, batched, idempotent, non-blocking, and unable to
  break gameplay.
- `frontend/src/utils/errorReporting.js` reports uncaught errors, unhandled
  promise rejections, and React error-boundary catches as a
  `frontend_error_reported` event through the same `trackEvent` pipeline. The
  payload is a fixed set of technical fields (error name/message/stack,
  component stack, route), each truncated client-side to 200 characters; it
  never carries PII, tokens, dilemma/answer text, or AI output, and a
  reporting failure can never affect the UX it describes.
- Event names use `snake_case`; schemas are versioned; `event_id` is the
  idempotency key.
- Never collect raw email, auth tokens, IP addresses, full dilemma response
  text, or AI analysis in client event properties.
- Shared fields include anonymous and session identity, occurrence time,
  platform, app version, locale, device-declared IANA-style timezone, referrer
  origin, filtered UTMs, and experiment assignment. No analytics property may
  carry unlisted public-profile IDs, room codes, link paths, email, tokens,
  answer/dilemma text, or AI analysis; backend validation enforces the same
  rule for malicious or stale clients. Timezone is never inferred from an IP
  and is presented as `unknown` for historical rows. Raw first-party analytics
  have a 90-day TTL.
- `/admin/analytics` consumes privacy-safe aggregates from
  `/admin/analytics/overview` and intentionally has a separate, Notion-like
  operational visual language from the public horror-themed product.
  `summary.registeredUsers` (TASK-128, ADR-058) is a lifetime `Select=COUNT`
  scan of `users_table` excluding `anon#` claim-lock rows, not scoped by the
  `days`/`platform` filters like the rest of the summary; it reuses the same
  60-second overview cache and falls back to `null` on a scan error. The
  screen itself (`AnalyticsAdminScreen.jsx`) is single-panel tabs
  (`role="tablist"`/`tabpanel`, one section mounted at a time) driven by
  sidebar clicks, not the former continuous scroll-spy: only the KPI band
  (including `registeredUsers`) stays always visible above the active tab.
- The admin-only Daily Moral Crime tab (`TASK-197`) combines generic
  privacy-safe `daily_moral_crime_*` events with the current global aggregate
  vote row. Event-funnel identities respect the existing period/platform
  filters; the distribution is explicitly labeled all-platform because the
  participant table intentionally does not carry platform on its aggregate.
  The overview reads that one known `(dayKey, "aggregate")` primary key with
  a projected `GetItem`, never scans or returns participant rows, and marks
  the aggregate unavailable rather than substituting zero on a DynamoDB error.
- `TASK-215` added the same per-identity-funnel treatment for Party Room and
  Moral Duel, previously only visible as flat rows in `eventCounts`: `party`
  (`build_party_room_analytics`) is a per-participant funnel
  (`party_room_entered` -> `party_room_vote_submitted` ->
  `party_room_recap_shared`) plus separate host-only action counts
  (create/start/advance/rematch), kept out of the funnel itself because only
  the host ever fires those and mixing them in would undercount participants
  as "narrowing"; `duel` (`build_moral_duel_analytics`) is
  `challenge_share_ready` -> `challenge_landing_viewed` ->
  `challenge_joined_client` -> `challenge_completed_client` ->
  `challenge_compare_viewed`, intentionally counting distinct identities
  across *both* the creator and invitee side since the loop is inherently
  two-sided. Both reuse the identical stage-set/identity-count logic via a
  shared `_build_identity_funnel` helper rather than a third copy of Daily's
  inline version. `TASK-216` added `interactionBreakdowns`
  (`build_interaction_breakdowns`): `mode_selected` broken down by its own
  `mode` property, `share_clicked` by `channel`+`object_type`, and an
  `auth_prompt_clicked`/`auth_prompt_shown` click-through rate per `surface` -
  none of these were answerable from the flat per-event-name counts alone.
  Fixing this exposed a real instrumentation gap it would otherwise have
  reported misleadingly: the Party Room home-screen button fired no
  `trackEvent` at all, and the Daily button only fired its own dedicated
  event, so `mode_selected` in practice only ever reflected the Solo
  Evaluation button; `HomeScreen.jsx` now fires `mode_selected` from all
  three home CTAs (`evaluation`/`daily`/`party`) so the breakdown is
  comparable across modes. Separately, `TASK-200` (still open, unrelated to
  this fix) documents that `challenge_token` is silently dropped from every
  analytics event by an overly broad "token" substring filter on both the
  ingest validator and the dashboard's property normalizer - the new Duel
  funnel above does not depend on `challenge_token` (it counts by event name
  and identity, not by joining on the token), so it is unaffected, but a
  future per-challenge (rather than per-identity) Duel report would need
  TASK-200 resolved first.
- Growth plan Phase 0/1 (`TASK-41`/`33`/`156`, 2026-09-01) added
  `retentionCohorts` (`build_retention_cohorts`): pooled D1/D7 retention, an
  identity being "active" defined as at least one analytics event on a given
  UTC calendar day (matching the daily trend's own per-day user count),
  cohort day being the identity's earliest event within the caller's already
  period/platform-filtered window (left-censored at the window start,
  documented in the response rather than hidden), and a rate withheld below
  30 identities in the cohort rather than shown noisy - the same
  skeptical-analyst sample floor `TASK-166` established for challenge volume.
  `viralCoefficient` (`build_viral_coefficient`) is completed Duel referrals
  per share attempt, broken down by channel. Both this and the sibling
  `creativeVariants` (`build_creative_variant_breakdown`, per-variant
  conversion) are joined to the *recipient's* side purely through the
  anonymous `utm_source`/`utm_content` tag the *sharer's* link carried
  (`frontend/src/utils/attribution.js`'s `withShareAttribution`), read back
  via `_parse_utm` in `normalize_analytics_event` - a field that had been
  written to DynamoDB since Daily Moral Crime's "Ask the Audience" share
  (`DAILY_SHARE_PARAMS`) but that nothing on the read/dashboard side had ever
  parsed back out until now. This deliberately avoids `challenge_token`
  (`TASK-200`, kept excluded, same treatment as `room_code`/`public_id`) as
  the join key. `getShareCreativeVariant` in `attribution.js` deterministically
  buckets a sharer's own `anonymousUserId` into one of three Duel-invite
  creative variants (`archetype`/`radar`/`provocative`) so the same person
  always sees and sends the same framing across sessions; every outbound Duel
  share link (`ResultsScreen.jsx`, `ChallengeLandingScreen.jsx`,
  `ChallengeCompareScreen.jsx`) now carries this tag. Separately,
  `ResultsScreen.jsx`'s generic result-share section (`TASK-156`) now leads
  with one primary action - the stories-format share card via
  `shareOrDownloadCard`, which already opened the native share sheet with the
  image attached where supported - instead of several equal-weight buttons
  (WhatsApp/Facebook text-only, two separate card-download buttons) that
  produced no single ready-to-send flow; the older buttons remain as a
  de-emphasized "share another way" row, not removed, and the card's
  accompanying share text now also carries the same UTM tag.
- Growth plan Phase 1 continued (`TASK-219`/`220`/`221`/`222`, 2026-09-01)
  added four same-identity copy A/B tests: login-prompt framing across the
  three hard-gate surfaces (`results_challenge`/`challenge_join`/
  `challenge_rematch` - the softer, optional `challenge_compare` pair-insight
  unlock is deliberately excluded, different semantics), home-screen CTA
  copy, the "Challenge a friend" button label, and the Party Room create
  button label. `frontend/src/utils/experiments.js`'s `getExperimentVariant`
  is the shared bucketing function every one of these four uses (namespaced
  by experiment name so two different experiments never correlate for the
  same person) - a sibling to, and deliberately not a replacement for,
  `attribution.js`'s existing `getShareCreativeVariant`, which keeps its own
  already-live hash format unchanged rather than risk reassigning users
  already bucketed into the `TASK-33` share-creative experiment. Backend:
  `build_experiment_breakdown` is one generic exposure->conversion-by-variant
  function (shown a copy variant -> did that same identity later fire the
  matching conversion event at all) reused by all four via the
  `COPY_EXPERIMENTS` registry, simpler than `build_viral_coefficient`/
  `build_creative_variant_breakdown` because every one of these four is a
  single person's own funnel, not a two-sided Duel invite needing a
  cross-identity UTM join. `PartyRoomHomeScreen.jsx` gained its first page-view
  event (`party_home_viewed`) since it previously tracked nothing until a
  room was actually created.
- `TASK-300` (2026-09-10): `/admin/analytics/overview` was found to always run
  two full unbounded `Scan`s of `user_analytics`/`product_events` regardless
  of the requested `days` window, with CloudWatch confirming the Lambda's
  daily max `Duration` climbing toward the shared 30s Lambda/API Gateway
  timeout as the tables grew (ADR-137). `TASK-300.1` (ADR-138) adds a new
  table, `analytics_daily_aggregates` (one item per UTC calendar day, hash
  key `dayKey` only), for the dashboard's purely additive ("category A")
  fields: `eventCounts`, `sourceCounts`, `platformCounts`/`platformBreakdown`,
  `languageCounts`, `timeZoneCounts`, `appVersionCounts`, `topDilemmas`,
  `interactionBreakdowns`, and the additive half of `daily`
  (`events`/`web`/`android`/`ios`/`unknown`). `track_analytics_event`/
  `ingest_analytics_events` (`backend_fastapi.py`) each issue exactly one
  extra `UpdateItem` `ADD` per event (product events batch to one call per
  distinct day in the batch, not one per event) on top of the existing
  raw-row write, computed via `_scalar_aggregate_increments` from
  `normalize_analytics_event`'s own output so the write and read paths can
  never disagree; a failed aggregate update is caught and logged inside
  `_apply_daily_aggregate_increments` itself and can never fail the caller's
  raw write or ingest response. Attribute names are dynamic
  (`namespace__platform__escaped-value...`); every dynamic value segment is
  escaped first (`_escape_analytics_aggregate_segment`, every `_` becomes
  `_-`) so the `__` delimiter used to join/split segments can never collide
  with a value that happens to contain an underscore.
  `/admin/analytics/overview` reads the requested window's aggregate items in
  one `BatchGetItem` (`_read_analytics_daily_aggregates`) and
  `build_analytics_overview` prefers them for the fields above when present,
  falling back to the original Scan-derived computation otherwise (missing
  table, transient read error, or a caller - existing unit tests included -
  that does not pass `aggregate_items`); this fallback is why the full Scans
  are not removed yet.

  `TASK-300.2` (ADR-139) adds the identity-Set ("category B") fields to the
  *same* per-day item, reusing the one `BatchGetItem`/`UpdateItem` already in
  place rather than a second table: every funnel (generic, Daily Moral
  Crime, Party Room, Moral Duel), D1/D7 retention (`daily.users` too, now
  that the underlying per-day active-identity Set exists), viral
  coefficient, creative variant breakdown, and all four copy experiments.
  `_set_aggregate_increments` derives an event's stage/experiment membership
  from the same module-level registries the Scan-derived builders already
  used (`GENERIC_FUNNEL_STAGES` - promoted from a function-local list to a
  module constant for this - `DAILY_MORAL_CRIME_ANALYTICS_STAGES`,
  `PARTY_ROOM_ANALYTICS_STAGES`, `PARTY_ROOM_HOST_ACTION_EVENTS`,
  `MORAL_DUEL_ANALYTICS_STAGES`, `COPY_EXPERIMENTS`), so a future new funnel
  stage or experiment only needs adding to one registry, not two. Every
  affected builder (`_build_identity_funnel`,
  `build_daily_moral_crime_analytics`, `build_party_room_analytics`,
  `build_moral_duel_analytics`, `build_retention_cohorts`,
  `build_viral_coefficient`, `build_creative_variant_breakdown`,
  `build_experiment_breakdown`) is split into a pure core computation plus a
  thin Scan-derived wrapper, so the aggregate-derived path calls the exact
  same arithmetic instead of a second, independently-maintained copy of it.
  Implementing this surfaced that DynamoDB bills `UpdateItem` by the item's
  post-write size, not the delta, and this table's access pattern (every
  write for "today" landing on one key) makes a small fixed provisioned WCU
  number unsafe once the item is wide enough to matter - so
  `analytics_daily_aggregates` moved from `TASK-300.1`'s original 5 RCU/3
  WCU provisioned choice to `PAY_PER_REQUEST` billing, a documented,
  low-cost (a few cents/month at current traffic) Free Tier exception.
  `abuseMonitoring`, `recentEvents`, `dataQuality`, `summary`, and
  `daily.sessions` are the only fields still fully Scan-derived, pending
  `TASK-300.3`/`.5`.

  `TASK-300.3` (ADR-140) moves `abuseMonitoring`/`recentEvents` off the
  `days`-scoped Scan too - neither needs it, both need only a short fixed
  recent window (`RECENT_ACTIVITY_WINDOW_HOURS = 48`) read via a new sparse
  `DayIndex` GSI on `user_analytics`/`product_events` (hash `dayKey`, range
  `timestamp`/`occurredAt`), Queried per day-key bucket instead of a full
  Scan. `dayKey` is written by `track_analytics_event`/
  `ingest_analytics_events` alongside every raw row from this deploy
  forward; a row from before it has no `dayKey` and is simply absent from
  the index, which self-heals within 48 hours since neither panel ever
  looks further back than that. The response now names the window it used
  (`abuseMonitoring.windowHours`, top-level `recentEventsWindowHours`) and
  `AnalyticsAdminScreen.jsx` renders it explicitly so the two panels'
  independence from the `days` selector is visible, not just documented.
  `analytics_overview` still calls `_scan_all_rows` for `dataQuality`/
  `summary` and the category A/B fallback path in this step - removing the
  Scans entirely is `TASK-300.5`.

  `TASK-300.4` (ADR-141) backfilled `analytics_daily_aggregates` for every
  historical day still inside the raw tables' 90-day TTL, via
  `backend/scripts/backfill_analytics_daily_aggregates.py` - a one-off,
  idempotent (`PutItem` full replace, never `ADD`) script that reuses the
  same `normalize_analytics_event`/`_scalar_aggregate_increments`/
  `_set_aggregate_increments` functions the live write path calls, run
  once against production with the user's explicit confirmation
  (`2026-06-12` through `2026-09-09`, 90 days). It is not part of any
  scheduled job; safe to re-run manually if ever needed, but not expected
  to be. Since `TASK-366` a re-run also deletes the replaced day's shard
  items (see below).

  `TASK-300.5` (ADR-142) is the final cutover: `/admin/analytics/overview`
  no longer Scans `user_analytics`/`product_events`/`users` at all, for any
  `days`/`platform` combination - `TASK-300`'s original problem (Lambda
  duration trending toward the shared 30s timeout) is fully resolved, not
  just reduced. `daily.sessions`/`summary.uniqueSessions` come from a new
  `activeSession` identity-Set dimension (keyed by `sessionId`, not
  `identity` - `_set_aggregate_increments`'s `add_to_set` gained a
  `member` override for this); `summary.knownAnonymousUsers` needed no new
  dimension at all, since `normalize_analytics_event`'s own `identity =
  anonymousUserId or "legacy-session:" + sessionId` already lets the
  existing unioned `activeIdentity` set be filtered by that prefix instead;
  `dataQuality.anonymousIdentityCoveragePct` needed one new purely-additive
  scalar (`hasAnonymousId`); `dataQuality`'s other three fields are pure
  arithmetic over data `TASK-300.1` already produces. `summary.registeredUsers`
  moved off its own full `users_table` Scan onto a write-time counter: a
  sentinel row (`REGISTERED_USER_COUNT_SENTINEL_SUB` in `users_table`)
  `upsert_user_record` increments exactly once per brand-new account
  (detected via `ReturnValues="UPDATED_OLD"` - no extra read), seeded once
  from the old Scan's real result (41) via
  `backend/scripts/seed_registered_user_count.py` before this deployed, so
  the figure never appeared to drop to zero. `_scan_all_rows` and
  `_count_registered_users` remain defined, but only as one-off script
  dependencies now - never called from a request path; a future change
  must not reintroduce either into the hot path. Fixed one small
  pre-existing inconsistency along the way: the per-day `daily.sessions`
  accumulation used to count the `"unknown"` sessionId placeholder as a
  real session, unlike `summary.uniqueSessions`' own definition a few
  lines below it - both now agree.

  `TASK-366` (ADR-155, 2026-09-30) shards each day's aggregate: the live
  write path sends each event (or client batch) to one of 16 items
  `<day>#00`..`<day>#15`, chosen by a stable SHA-256 hash of the event's
  `identity` (`_analytics_aggregate_key`), so an identity's Set memberships
  always sit in one shard. `_read_analytics_daily_aggregates` requests the
  unsharded `<day>` item plus all 16 shards for every day in the window
  (~1,500 keys, ~16 `BatchGetItem` calls for 90 days) and
  `_merge_analytics_aggregate_shards` folds them back into one item per day
  (counters summed, Sets unioned, latest `expirationTime`), so the parsers
  and `build_analytics_overview` are unchanged. The unsharded item still
  holds pre-sharding history and anything the backfill script rewrites;
  that script now also deletes the day's shard items when it replaces the
  unsharded one, or post-sharding events would count twice. Replaying real
  September traffic through the real functions measured 3-4.4x fewer WCU
  per event at current volume and 7.9x at ~20x volume, and the largest item
  on the busiest day drops from 28.6KB to 8.8KB. Before this, the single
  item would have reached DynamoDB's 400KB item cap at roughly 900 daily
  identities, after which every aggregate write for that day would have
  failed silently. `TASK-367` (same date) removed the unused `ActionTypeIndex`
  GSI from both `user_analytics` and `product_events`; the raw tables now
  carry only `DayIndex` (plus `AnonymousUserIndex` on `product_events`).

  `TASK-305` (ADR-143, 2026-09-10) added a "Growth gates" panel at the top
  of `AnalyticsAdminScreen.jsx`'s `growth` tab (now the default landing tab
  instead of `trends`), computing `doc-2`'s four measurable validation
  gates (short-test completion, result-to-share, Duel open-to-complete,
  D7 retention) against their own named thresholds from data the response
  already carries (`funnel`, `moralDuel.eventFunnel`, `retentionCohorts`) -
  frontend-only, no backend change - plus a North Star proxy (distinct
  identities reaching the Duel `completed` stage) explicitly labeled as a
  proxy rather than `doc-2`'s literal definition (distinct completed
  *challenges*), since `challenge_token` is deliberately excluded from
  analytics for privacy (TASK-200) and an exact count would need a new
  non-identifying server-side counter (`TASK-304`). The same audit found
  a genuine, higher-priority instance of `TASK-300`'s original
  Scan-on-every-request bug on `GET /users/me/archetype`/`duel-stats`
  (routine user-facing pages, not an admin-only dashboard - `TASK-301`).

  `TASK-303` (2026-09-14) closed the one gap that audit found: `doc-2`'s
  fifth gate, "invitees creating another challenge", had no tracking at
  all. Unlike the other four, it needed a real (small) backend addition -
  `MORAL_DUEL_ANALYTICS_STAGES` already tracks both `joined` (invitee) and
  `challengeCreated` (creator) as identity Sets for the existing Duel
  funnel, on both the Scan-derived and write-time-aggregate paths, so the
  new `moralDuel.inviteesCreatingAnotherChallenge` field
  (`_invitee_creates_another_challenge_rate`) is a pure intersection of
  Sets that already existed - no new write path, no backfill, no
  `challenge_token` involved. Like every other write-time-aggregated
  dimension here, it answers "did this identity have both roles within the
  period", not "was the invite strictly before the challenge they went on
  to create" - a per-day identity Set has no cheap way to preserve
  within-window event order, the same accepted limitation as retention/
  copy-experiment gates. Below `RETENTION_MIN_COHORT_SAMPLE` (30) invitees
  the rate is withheld the same way every sibling gate withholds a noisy
  one. Surfaced in the "Growth gates" panel without a pass/fail verdict -
  `doc-2` defines this gate as "tracked and improving each release," not a
  fixed percentage like the other four, so the panel's table gained a
  neutral "Tracked" status alongside its existing pass/fail badges instead
  of forcing this gate through that binary.
- Abuse monitoring groups events using a server-generated, HMAC-peppered network
  pseudonym where available, falling back to anonymous or session identity. The
  dashboard returns only a short derived mask, behavioral counts, thresholds,
  and reason codes; it never returns the source IP or full user-agent.
- `watch` and `suspicious` are review signals, not proof that an identity is a
  bot. Platform filters also apply to abuse aggregates so web and Android remain
  directly comparable.
- Analytics administration is restricted exclusively to a verified Cognito ID
  token with `cognito:groups` containing `admins`. The existing Standard SSM
  SecureString is retained only as an internal HMAC pepper for network
  pseudonyms, not as a client-supplied access credential.
- Growth intelligence runs as a scheduled GitHub Actions report, not in the
  product runtime or AWS. It reads only aggregate Search Console, GA4,
  PageSpeed, Google Play acquisition-report and Android Vitals signals, then
  produces a private artifact and optional manually requested review issue.
  It has no publishing, listing-edit, asset-upload, release, or web-content
  mutation capability. GitHub OIDC exchanges a short-lived token for a
  keyless Google service account restricted to this repository; no static
  credential is available to the frontend, Lambda, Android APK, or GitHub
  Secrets.
- Google Play listing text is supplied as a checked-in human-maintained
  snapshot for character-limit review; the reporting identity intentionally
  lacks the store-listing edit permission. Actual ASO listing changes belong to
  `TASK-79` after the social MVP and require explicit human approval.
- GA4 is optional and web-only. The Google tag must not be requested before
  explicit consent stored in the first-party `mtm_web_analytics_consent` cookie
  (180 days). The deployment pipeline injects `GA4_MEASUREMENT_ID` only into
  the web build. All Google advertising-related consent states remain denied,
  Google signals and ad-personalisation signals are disabled, and consent can
  be changed from the persistent Privacy preferences control. The native app
  continues to use only the existing first-party analytics pipeline.
- The `configure_ga4_retention` input of
  `.github/workflows/growth-intelligence.yml` enables a manual-only, narrowly
  scoped administration job. The scheduled report remains read-only; this
  separately gated job exchanges GitHub OIDC for the existing Google service
  account, updates only GA4 event and user retention fields to `TWO_MONTHS`,
  then reads them back to verify the result. It never deploys the web app or
  APK.
- The public Privacy, Cookie, and Terms routes are `/privacy`, `/cookies`, and
  `/terms`. `growth-intelligence/data-safety.md` is the versioned source for
  the Google Play Data Safety declaration; it maps the Android data flows and
  retention to the form, but an owner must still manually verify and submit the
  declaration in Play Console before it can truthfully be called published.
- Groq receives the prompt data necessary to generate requested analysis.
  First-party storage does not retain the prompt/output as an account profile or
  analytics field; Groq's published inference policy permits up to 30 days for
  reliability/abuse monitoring unless its Zero Data Retention control is enabled.
  The current product has no payment, receipt, or entitlement data; any future
  billing design must define its retention and legal-obligation exception first.

## Organic discovery architecture

- Non-brand organic discovery is served by eight hand-authored, intent-led React
  routes: English and Italian versions of the moral-dilemma test, ethical
  dilemmas, moral-dilemma game and moral-dilemma questions. Content lives in
  `frontend/src/content/seoLandings.js`; the shared screen is
  `frontend/src/screens/SeoLandingScreen.jsx`. The game page opens a Party Room
  first and the solo test second (`ADR-179`); the others open the solo test
  first. The questions page shows dilemmas and votes from one reply of
  `GET /dilemmas/by-ids` (`components/DilemmaVoteList.jsx`, `ADR-180`).
- Each landing has its own canonical URL, reciprocal `hreflang` pair,
  visible FAQ, internal links, FAQ/WebPage/Breadcrumb structured data, and a
  matching `sitemap.xml` entry. These routes must remain editorial pages, not
  programmatically scaled keyword variants, and must not claim to diagnose a
  person or determine moral worth.
- GA4 remains web-only and optional. Once its tag was loaded after affirmative
  consent, the first displayed result sends only the parameter-free
  `result_viewed` event to GA4. First-party analytics remains the complete
  product telemetry source; no email, user ID, answer, token, or event
  property is sent to GA4.
- The scheduled Growth Intelligence report also contains a zero-AWS-cost demand
  radar. It starts from a small, checked-in bilingual seed set, uses a
  read-only autocomplete signal for wording, compares candidates with current
  coverage and Search Console rows, and can optionally enrich exact queries
  from a human-exported Keyword Planner CSV. Directional suggestions are never
  presented as volume or certain demand; no Google Ads credential, campaign,
  or mutation capability exists in the workflow.
- Search Console is collected twice in the same read-only window: a detailed
  query/page/device/country dataset for diagnosis and a query/page aggregate
  for thresholds, ranking and radar matching. The workflow retains compact,
  private aggregate report artifacts for 90 days and reads prior artifacts only
  through the GitHub Actions read permission; unavailable history is non-fatal.
- **Unattended weekly loop** (`TASK-396`, `ADR-171`): on Wednesdays
  `weekly-growth-snapshot.yml` writes analytics totals to the `growth-data`
  branch (public, totals only, via `scripts/weekly_growth_snapshot.py`, with
  the keyless read-only role in `backend/terraform/github_oidc.tf`, `ADR-172`);
  the
  cloud routine reads them, works on a `routine/*` branch and marks a
  finished commit `[pubblica]`; `pubblicazione-automatica.yml`, which calls the
  shared publishing of the `metodo` repository (`ADR-174`), tests the merge,
  refuses what needs the user (`versionCode`, Terraform, workflows,
  dependencies, agent rules), runs `scripts/controlla.sh`, deploys and reverts
  if the live site is not well. The routine's own rules and run log are in
  `doc-3`, the shared ones in `REGOLE-COMUNI.md`. Every module in
  `backend/tests` runs both there and in `deploy.yml`, with AWS pointed at an
  unreachable endpoint.
- PageSpeed is measured for home plus every configured bilingual discovery
  landing, with mobile/desktop results named by route. The audited URLs carry
  `mtm_audit=1`, which makes `trackEvent` send nothing, so the report no longer
  counts itself as visitors (`TASK-392`). Any new automated page check of ours
  must use the same parameter. Play Vitals retries only
  transient rate/server failures with bounded backoff; it never performs a
  Play mutation or turns a source outage into a product failure.

## Cost and operational constraints

- AWS Free Tier is a mandatory architecture default. For every new AWS
  capability or material change, verify official current pricing, account and
  Region eligibility, shared allowances, expiry conditions, and forecast usage;
  select and configure a technically adequate Free Tier option whenever one
  exists. Serverless or pay-per-use is not equivalent to Free Tier.
- If a Free Tier solution is not technically adequate or will be exceeded, stop
  before provisioning. Present cost, alternatives, trade-offs, owner, budget
  guardrail, and kill switch; require explicit approval and record the exception
  in Backlog.md and the ADR log.
- Groq remains free-tier-only unless explicitly approved.
- Batch analytics writes and cache/persist generated content.
- Use ordinary HTTP for both asynchronous Moral Duel and Party Room (ADR-050
  supersedes the earlier WebSocket-for-Party-Room default): Party Room state
  (presence, current dilemma, timer, votes) is read via client polling over
  the same API Gateway HTTP + Lambda + DynamoDB pattern, with the reveal
  countdown synchronized by a server-provided deadline timestamp rather than
  a push per tick. This avoids API Gateway WebSocket's introductory-only
  Free Tier and its `$connect`/`$disconnect` connection lifecycle entirely.
- Generate social cards client-side or from cached deterministic templates:
  `frontend/src/utils/shareCard.js` renders the Stories (9:16) and square
  (1:1) archetype cards on an offscreen canvas, with no AI and no server
  round trip. Since 1.14.0 (`TASK-384`/`ADR-168`) a card share on Android
  goes out as text and link through `@capacitor/share`, because the WebView
  implements neither `navigator.share({files})` nor `<a download>` (the
  `TASK-32` assumption was wrong: every Android card share did nothing);
  attaching the image there is `TASK-387`. On the web the card is shared as a
  file via the Web Share API, or downloaded where that is missing, and its
  text with the link is also copied to the clipboard so the link survives
  apps that drop text sent with an image.
- Sharing (global pattern, `TASK-383`/`TASK-384`/`TASK-385`, `ADR-168`):
  every link sent to another person is built with `shareUrlFor` in
  `frontend/src/utils/share.js` (public origin `https://moraltorturemachine.com`
  on native, where `window.location.origin` is `https://localhost`; current
  origin on the web) and tagged with `withShareAttribution` and a campaign.
  Text shares go through `shareMessage`, Duel links through the
  `ChallengeLinkShare` component. A "shared" analytics event fires only for a
  completed share (`trackShareOutcome`); a dismissed sheet sends
  `share_sheet_dismissed` and an error `share_failed`, both with `surface`.
  Share counts before 1.14.0 include dismissed and broken shares.
  `generateShareCardDataUrl` (`TASK-133`) also takes an optional `dimensions`
  array (the same `{subject, value}` shape as the Results radar chart) to draw
  a mini bar chart plus the archetype's `strength`/`blindSpot` lines, since an
  emoji-and-quote card alone carried no real content to share. `shareCard.js`
  also exports `generateDuelCardDataUrl`/`shareDuelCard` (`TASK-134`), a
  Stories-sized card for the Moral Duel comparison itself (both archetypes,
  overall compatibility %, most aligned/divergent dimension) rendered from
  `GET /challenges/{token}/compare`'s response only - never raw per-dilemma
  answers, same constraint as the JSON response itself. `generateDailyCardDataUrl`/
  `shareDailyCard` (`TASK-225`) is the Daily Moral Crime card: previously the
  only game mode with a real, already-computed population comparison (the
  day's aggregate vote split) but no shareable card at all, only a text-only
  native share. Its headline is the real share of voters who chose the same
  option as the viewer (`results.firstPct`/`secondPct`, whichever matches
  `choice` - never fabricated, the same numbers already shown on screen
  after voting), the same you-vs-the-real-crowd hook the Duel compatibility
  card and Party's Moral Minority award already use. The archetype card's
  own population percentile ("X% share your archetype") stays deferred per
  `TASK-28`'s original note: `moral_profiles` had 127 rows total (2026-09-01
  check, ~9 per archetype across 14 buckets) - not enough for a stable
  percentage without risking a real-but-noisy number, so this is parked
  until the population is meaningfully larger, not built prematurely.
  Since `TASK-233`, all 4 cards share one "dossier" visual system built from
  a small set of reused canvas helpers in `shareCard.js`
  (`drawDossierFrame`/`drawDossierHeader`/`drawFooterSeal`/`drawGlow`/
  `drawStamp`/`drawStatBar`/`drawGrain`) instead of each function
  duplicating its own background/border/header/footer: a distressed-
  typewriter display face (Special Elite) for headlines/stamps paired with
  a data monospace (JetBrains Mono) for labels/numbers, the archetype's own
  color as a radial glow instead of a flat border, procedural film grain
  (no image asset), and rotated "stamped" headline text. Both fonts are
  loaded lazily (only when a card is actually generated, via a dynamically
  injected Google Fonts `<link>` + `document.fonts.load()`, raced against a
  1.5s timeout) so sharing never depends on that external call succeeding -
  on failure/timeout every `ctx.font` string's own `'Courier New'` fallback
  still renders correctly, the same font every card used before this
  redesign. All 4 `generate*CardDataUrl` functions (and their 4
  `share*Card`/`shareOrDownloadCard` wrappers) are `async` because of this.
  Stat bars (dimension bars, the Daily choice breakdown) always draw the
  label/value line first and the filled track strictly below it at a y
  computed from the label's own (possibly wrapped) rendered height, so a
  bar can never visually overlap its own label - a `label | track | value`
  single-row grid layout tried first did exactly that, one of the design
  iteration's caught bugs. Card heights are fitted to their own content
  (`generateDuelCardDataUrl`/`generateDailyCardDataUrl` use fixed shorter
  constants; `generatePartyRecapCardDataUrl` computes its height from the
  actual award-row count and whether a group archetype block renders,
  before creating the canvas) rather than the original flat 1920 stories
  height, which left 600+px of empty canvas above the footer on every card
  except the Solo Archetype one. The Solo Archetype card's `'stories'`
  format is the one deliberate exception, kept at the exact native
  1080x1920 Instagram/WhatsApp Stories resolution (accepting some empty
  space) since it is the one card actually posted to a Stories placement,
  where landing on the native resolution avoids letterboxing.
- Avoid SMS. Use FCM only after an explicit opt-in value moment.
- Reassess Cognito at 8,000 MAU and before exceeding the 10,000 MAU free tier.
- Every new variable-cost service needs an owner, budget alarm, and fallback.
- The first abuse-protection layer is an in-memory sliding-window guard in each
  warm Lambda container: 120 total requests/minute, 12 AI requests/minute, 30
  analytics batches/minute, 10 authenticated-write requests/minute, 15 Moral
  Duel write requests/minute, and 60 public unauthenticated read
  requests/minute (profile reads, challenge teaser/compare, batch dilemma
  lookup - `TASK-67`) per transient network source by default. It adds no AWS
  service, is configurable through Terraform, and is deliberately best-effort
  rather than a globally consistent distributed limit.
- **Keyless deploys** (`TASK-262`, `ADR-173`): `deploy.yml` and
  `tail-logs.yml` assume `moral-torture-machine-github-deploy`
  (`backend/terraform/github_deploy.tf`) from `main` in the `prod`
  environment; GitHub stores no AWS key. The role covers the resources named
  after this project and cannot change itself. Every Lambda role carries the
  permissions boundary defined there: a new one must too, or the deploy fails.
  A new AWS service needs an administrator first (`docs/OPERATIONS_RUNBOOK.md`).
- `TASK-104`/`TASK-129`/`TASK-399`: every 4xx/5xx response (including an
  uncaught exception) goes through a `notify_ops_of_errors` middleware. A 5xx,
  or a 400/404/422 on a write to a real route, emails the existing
  `ops_alerts` SNS topic (`ADR-174`); every one persists an item to the
  `ops_error_alerts` DynamoDB table (`backend/terraform/main.tf`,
  `PAY_PER_REQUEST` since `TASK-282`, 30-day TTL), coalesced to at most one
  notification+row per
  `(status_code, path signature)` pair per
  `OPS_ERROR_NOTIFICATION_COOLDOWN_SECONDS` (default 600s) per warm Lambda
  container, so an ordinary burst of the same expected 4xx (e.g. a repeated
  Duel 409) cannot flood the owner's inbox. The "path signature" is the
  matched route template (`request.scope["route"].path`, e.g.
  `/party-rooms/{room_code}`) when the router resolved one, so different
  resource instances of the same endpoint coalesce together instead of one
  alert each; a burst-guard 429 never reaches the router, so it falls back to
  the burst guard's own rule name (e.g. `rate_limit:party_room_poll`) instead
  of the literal parameterized path (ADR-059). IAM grants only `sns:Publish`
  on the ops_alerts topic and the usual table CRUD on `ops_error_alerts`; a
  notification/persistence failure is caught and never affects the response
  it describes. `.claude/commands/ops-alerts-sweep.md` (`TASK-130`) is a
  project skill that scans/groups/triages that table and deletes only the
  rows it can confidently resolve, routing anything else through the normal
  Backlog.md process instead of touching product code itself.
- Link previews of shared profiles (`og/profiles/*.html`, `TASK-30`) are
  written by the API, not by the site build: the upload excludes them, the API
  deletes them with the profile, and the bucket expires them after 365 days
  (`TASK-398`, `ADR-175`).
- `TASK-131`: `GET /robots.txt` on the API domain returns a `200` disallow-all
  instead of a `404` - the API is not the indexable site (the frontend serves
  its own via CloudFront/S3), so a bot probing the API host directly used to
  keep triggering the ops error alert above for pure noise.
- `AnalyticsEvent.validate_properties` screens both the property *key* (blocks
  `email`/`password`/`token`/`secret`/`ip`/`analysis` tokens) and, since
  `TASK-65`, the property *value* (rejects a string that looks like an email
  address or a JWT/bearer token), so an innocuously-named field can't leak PII
  into the event store at ingestion time.
- API Gateway access logs record a route key rather than a literal request path
  and do not store the raw source IP, so unlisted profile/challenge/room tokens
  do not enter access logs. Application alerting likewise stores the matched
  route template or an explicit rule signature, never an unmatched literal
  path. Stronger distributed enforcement or AWS WAF requires a new cost/Free
  Tier review and explicit approval.
- Cost cap (`TASK-380`, 2026-11-15, replaces `TASK-8`'s $200 budget): the user
  allows at most 2 EUR a month for the whole AWS account, which this project
  shares with job-radar, smartchess, ai-autofiller and wa-summarizer. The
  account-wide budget (2 USD), two Lambda-traffic alarms and an automatic kill
  switch (every Lambda to reserved concurrency 0, every API Gateway API's
  endpoint disabled and stages throttled to 0) live in the job-radar repo,
  `infra/guardrail.tf`; this repo no longer defines a budget. A deploy of this
  stack resets the kill switch for this stack's Lambda and API. The 12-month
  Free Tier expired at the end of October 2026, so ~0.30 USD/month is now the
  normal spend; any launch traffic beyond that will trip the cap. Separately,
  four CloudWatch alarms (Lambda errors/duration, API Gateway 5xx/latency)
  post to this stack's `ops_alerts` SNS topic. Recipient and first-response
  steps for every notification are in `docs/OPERATIONS_RUNBOOK.md`.
- The Lambda IAM policy must grant `dynamodb:BatchWriteItem` (used by
  `product_events_table.batch_writer`) and `dynamodb:DeleteItem` explicitly —
  neither is implied by `PutItem`. A missing `BatchWriteItem` grant silently
  discarded every `POST /analytics/events` batch (both platforms) from launch
  until this was found and fixed; see the ADR log.

### AWS Free Tier audit snapshot — 2026-07-29

The live check used AWS CLI profile `personal`; July month-to-date unblended AWS
cost is effectively USD 0. The zero bill does not remove the configuration
conflicts below.

| Component | Live state | Classification |
|---|---|---|
| Lambda | 512 MB, 30 s; July cost USD 0 | Aligned at current traffic; perpetual Lambda allowance still needs usage monitoring |
| API Gateway HTTP API | July cost USD 0 | Conditional: its service Free Tier is introductory, so account eligibility and expiry must be checked |
| DynamoDB application tables | Since `TASK-368` (2026-09-30) every app table is `PAY_PER_REQUEST`; the seven formerly provisioned ones carry an `on_demand_throughput` cap | Accepted exception by user decision (ADR-157): ~USD 0.01/month for the seven switched tables at September volume, in exchange for no throughput ceiling. Before that, `dilemmas`, `user-analytics` and `product-events` were already on-demand, whose request usage does not use the provisioned-capacity Free Tier; measured against real 14-day CloudWatch peaks and closed as an accepted no-migration exception (TASK-88, 2026-09-02): `dilemmas` traffic is negligible (already ~USD 0 on-demand, no headroom to gain), `user-analytics`/`product-events` see ~128 RCU bursts driven by internal analytics/ops tooling scans that a small fixed provisioned allocation would throttle against |
| DynamoDB state/legacy tables | Two Terraform lock tables also use `PAY_PER_REQUEST`; the unprefixed legacy dilemma table was removed 2026-09-02 (`TASK-90`) | Aligned; lock tables are meta-infrastructure outside the app's naming convention, not a Free Tier conflict |
| DynamoDB PITR | Enabled on dilemmas and user analytics | Accepted cost (ADR-048, `TASK-89` closed): no Free Tier allowance exists for PITR, but at current table sizes (~7MB largest) the real cost is a fraction of a cent/month, not worth the effort to change. `story-flows` (also PITR-enabled) was deleted 2026-09-02 with the dormant Story Mode feature (TASK-185); its 2 rows were exported before deletion |
| SSM Parameter Store | Two Standard SecureString parameters | Aligned; Standard tier has no additional Parameter Store charge at standard throughput |
| CloudWatch Logs | Two groups, seven-day retention, about 3.5 MB stored; July cost USD 0 | Aligned at current usage; keep ingestion, queries, metrics, and alarms within their allowances |
| S3 and CloudFront | About 1.45 MB frontend assets, 86,962 July CloudFront requests, and about 0.62 GB transfer; July cost effectively USD 0 | Aligned at current usage, but recheck plan/allowance before traffic campaigns |
| Cognito for this product | Essentials tier, live in production since `TASK-11`/`5` (Google login); native email+password added on top (`TASK-227`) | Aligned for direct/social sign-in up to the current 10,000 MAU allowance (`TASK-21` is the checkpoint to revisit before that); no SMS, M2M, Plus, or paid add-ons |
| Party Room realtime | Live in production since `TASK-46`/`47` (ADR-051), with several since-fixed incidents (`TASK-132`, `TASK-191`, `TASK-199`) and feature work (`TASK-209`-`213`) | Uses HTTP polling over the already-provisioned API Gateway HTTP + Lambda + DynamoDB stack (2 tables, bumped 1/1 -> 5/5 after `TASK-191`, on-demand since `TASK-368`) instead of API Gateway WebSocket, avoiding its introductory-only Free Tier entirely (ADR-050, `TASK-91` closed) |

### AWS cost snapshot — 2026-09-30 (`TASK-365`)

Measured with Cost Explorer (`RECORD_TYPE=Usage`), the Free Tier API and
CloudWatch. The net bill is USD 0 only because account credits offset every
usage line; gross usage was USD 0.06 (Jun), 0.17 (Jul), 0.29 (Aug) and 0.49
(Sep forecast). The account's 12-month Free Tier has expired: only
always-free offers remain, so API Gateway HTTP is billed from the first
request. The account also hosts the unrelated `ai-autofiller` stack, which
had near-zero traffic in September.

| Line (Sep 2026) | Usage | Gross USD |
|---|---|---|
| API Gateway HTTP (`moral-torture-machine-api`) | 150k requests; the 10-29k/day spikes coincide with Party Room polling days | 0.17 |
| DynamoDB on-demand writes | 238k WRU, of which ~147k from `analytics-daily-aggregates` in its first 20 days (wide per-day item billed on post-write size; sharded in `TASK-366`) and ~25k from the unused `ActionTypeIndex` GSIs (removed in `TASK-367`) | 0.17 |
| DynamoDB on-demand reads + PITR | 222k RRU (mostly admin/ops reads before `TASK-300`/`302` landed on 09-10/11, near zero since) | 0.03 |
| S3 | 0.58 GB stored, 4k PUT, 79k GET | 0.07 |
| Cost Explorer API | USD 0.01 per call; prefer the free `freetier get-free-tier-usage` for routine checks | 0.04 |
| Lambda, CloudWatch, SNS, KMS, CloudFront, DynamoDB provisioned/storage | Within always-free allowances (Lambda 15% of requests, 1.3% of GB-s) | 0 |

DynamoDB provisioned `ReadCapacityUnit-Hrs`/`WriteCapacityUnit-Hrs` count
provisioned capacity x hours, not traffic: 23/23 units put the account at
92.5% of the 18,600-hour allowance every month and tripped AWS's 85% alert.
`TASK-365` lowered `daily_moral_crime_votes` to 2/2, bringing the pool to
20/20 (80% on a 31-day month). The same day `TASK-368` moved all seven
provisioned tables to on-demand, so the pool is now 0/0 and that alert no
longer applies; the trade-off is described under Product constraints.

## Repository workflow

Task state, priority, dependencies, acceptance criteria, open questions, and
future work are maintained with the Backlog.md CLI. `ROADMAP_SOCIAL_GROWTH.md`
is a migration pointer only and must not be used as a second mutable task list.

The single check is `scripts/controlla.sh`: the same command runs before every
commit and in the automatic publishing of weekly runs (`ADR-174`).

`.claude/commands/routine-serale.md` (`TASK-108`) is a project slash command
(`/routine-serale`, or the trigger phrase "Vai con la routine serale") that
works through the `To Do` column autonomously, triaging each task as safe to
implement unattended versus needing the user. Since the standing commit and
push authorization of 2026-08-02 (`CLAUDE.md`) it pushes without asking, and
stops for an explicit confirmation only when the push would raise
`versionCode` (ADR-017); ADR-043 records the original, stricter protocol.

`.claude/commands/seo-analytics-status.md` (`TASK-195`) is a read-only
project skill (`/seo-analytics-status`) that reports the real state of
organic SEO, the Growth Intelligence/demand-radar/ASO automation, and the
analytics dashboard, by cross-checking Backlog.md task status against the
actual code (`sitemap.xml`, `robots.txt`, `seoLandings.js`, the GA4
consent gate) and the most recent real `growth-intelligence.yml` run
artifact rather than trusting a `Done` label alone - the same
find-and-route, never-modify-product-code principle as
`ops-alerts-sweep.md`/`app-walkthrough.md`.

`.claude/commands/analytics-optimize.md` (`TASK-223`) is `seo-analytics-
status.md`'s sibling for product/growth-funnel analytics instead of SEO: it
reads the real funnel/retention/A-B-test numbers by scanning
`prod-moral-torture-machine-product-events`/`-user-analytics` through the
scoped `mtm-analytics-ro` AWS CLI profile (`TASK-166`/ADR-097 - never the
root `default`/`personal` profiles) and feeding the raw rows into
`build_analytics_overview` itself rather than reimplementing the
aggregation, so its numbers always match what an admin would see in the
dashboard. Unlike the other read-only skills, it has a write mandate beyond
Backlog.md: given an A/B test where every compared variant has cleared the
same minimum-sample floor the backend already enforces and a two-proportion
z-test crosses significance, it can conclude the experiment by hardcoding
the winning copy and removing the losing variant's code path - but it still
stops for the user's explicit go-ahead before any push that raises
`versionCode`, the same standing rule as everywhere else in this repo.

## Release automation

- `.github/workflows/deploy.yml` builds and signs the release AAB on every push
  to `main` (job `android-build`). Its "Build web app" step now also injects
  `VITE_COGNITO_DOMAIN`/`VITE_COGNITO_CLIENT_ID`/`VITE_COGNITO_NATIVE_CLIENT_ID`
  from the `backend-deploy` job outputs, mirroring `frontend-deploy` - found
  during `TASK-18`/`TASK-86` follow-up work that these were missing from this
  job specifically: every Android build before this fix embedded an empty
  Cognito config, so `isGoogleAuthAvailable()` was always `false` on Android
  and `AuthButton` never rendered at all, regardless of how complete the
  native PKCE/Keystore code (`frontend/src/auth/authClient.js`) was. This is
  the likely root cause of `TASK-18`/`TASK-86` never having a device
  confirm a working Android login. The fix makes the *next* Android build
  carry real credentials, but does not itself constitute the device-level
  end-to-end verification those tasks' acceptance criteria still require.
- A separate job, `play-store-publish`, pushes that same AAB to Google Play
  through the Play Developer API (`r0adkll/upload-google-play`). Per ADR-017 it
  fires automatically, straight to the `production` track, whenever a push to
  `main` raises `versionCode` in `frontend/android/app/build.gradle` (detected
  by diffing that file against the prior commit); an ordinary push that leaves
  `versionCode` untouched still builds Android artifacts but never publishes.
  There is no human approval step between a version-bumped commit and a public
  Play Store release — see ADR-017 for the explicit trade-off and rollback path.
- Manual `workflow_dispatch` with `publish_to_play_store: true` remains
  available for ad-hoc publishes to a chosen `play_store_track`
  (`internal`/`alpha`/`beta`/`production`, defaulting to `internal`), independent
  of whether `versionCode` changed — useful for testing without a real bump.
- Authentication uses a dedicated Play Console service account whose JSON key is
  stored only as the GitHub secret `PLAY_STORE_SERVICE_ACCOUNT_JSON`; it is
  never written to the repository or persisted on the runner beyond the job.
- The Google Play Developer API itself is free; this does not add an AWS
  resource, workspace, or variable-cost service, so it sits outside the AWS
  Free Tier review process.
- Google Play requires at least one prior manual release on the target track
  before API-based publishing is accepted for that track.
