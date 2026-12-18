terraform {
  required_version = ">= 1.0"

  required_providers {
    aws = {
      source = "hashicorp/aws"
      # >= 6.13 specifically: aws_cognito_managed_login_branding (added 6.12)
      # has a known bug reading branding for a user pool with >1 app client,
      # fixed in 6.13. This pool has two (web, android).
      version = "~> 6.13"
    }
    null = {
      source  = "hashicorp/null"
      version = "~> 3.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

# Data source to get current AWS account
data "aws_caller_identity" "current" {}

# DynamoDB Table for Dilemmas
resource "aws_dynamodb_table" "dilemmas" {
  name         = "${var.environment}-${var.stack_name}-dilemmas"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "_id"

  attribute {
    name = "_id"
    type = "S"
  }

  # TASK-302: GET /get-dilemma and _pick_random_dilemma_base_ids (Party Room)
  # previously read the whole language's pool with a single, unpaginated
  # table.scan(FilterExpression=...) call - besides the RCU/latency cost on
  # the app's most-called endpoint, a single Scan page silently caps at ~1MB,
  # so if this catalog ever grew past that the pool would quietly lose
  # dilemmas with no error, not just get slower. A Query on this GSI is both
  # cheaper and correctly paginated (_query_all) instead of reading one page
  # and stopping. On-demand billing, same as the base table - no capacity to
  # plan for a catalog this size.
  attribute {
    name = "language"
    type = "S"
  }

  global_secondary_index {
    name            = "LanguageIndex"
    hash_key        = "language"
    projection_type = "ALL"
  }

  # Enable Point-in-Time Recovery for automatic backups
  point_in_time_recovery {
    enabled = true
  }

  tags = {
    Name        = "Moral Torture Machine Dilemmas"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

# DynamoDB Table for User Analytics
resource "aws_dynamodb_table" "user_analytics" {
  name         = "${var.environment}-${var.stack_name}-user-analytics"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "sessionId"
  range_key    = "timestamp"

  attribute {
    name = "sessionId"
    type = "S"
  }

  attribute {
    name = "timestamp"
    type = "N"
  }

  # TASK-367: ActionTypeIndex (hash actionType, range timestamp, projection
  # ALL) was removed - zero reads in September 2026 and no caller in code,
  # yet it replicated every write (~11k WRU/month). DayIndex below covers
  # the only bounded-recent reads the dashboard needs.

  # TASK-300.3/ADR-137: written by track_analytics_event alongside the raw
  # row (backend_fastapi.py's _analytics_day_key), so abuseMonitoring/
  # recentEvents can Query a short fixed recent window instead of Scanning
  # the whole table. Sparse index - rows written before this existed have no
  # dayKey and are simply absent from it.
  attribute {
    name = "dayKey"
    type = "S"
  }

  global_secondary_index {
    name            = "DayIndex"
    hash_key        = "dayKey"
    range_key       = "timestamp"
    projection_type = "ALL"
  }

  # Enable TTL to automatically delete old events after 90 days
  ttl {
    attribute_name = "expirationTime"
    enabled        = true
  }

  # Enable Point-in-Time Recovery for automatic backups
  point_in_time_recovery {
    enabled = true
  }

  tags = {
    Name        = "Moral Torture Machine User Analytics"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Track user behavior and interactions for analytics"
  }
}

# Idempotent product analytics events. This table replaces client-side funnel
# events in the legacy session/timestamp table while the server endpoint events
# continue to run during migration.
resource "aws_dynamodb_table" "product_events" {
  name         = "${var.environment}-${var.stack_name}-product-events"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "eventId"

  attribute {
    name = "eventId"
    type = "S"
  }

  attribute {
    name = "anonymousUserId"
    type = "S"
  }

  attribute {
    name = "occurredAt"
    type = "N"
  }

  # TASK-300.3/ADR-137: same purpose as user_analytics' own dayKey above -
  # written by ingest_analytics_events, sparse, self-healing.
  attribute {
    name = "dayKey"
    type = "S"
  }

  global_secondary_index {
    name            = "AnonymousUserIndex"
    hash_key        = "anonymousUserId"
    range_key       = "occurredAt"
    projection_type = "ALL"
  }

  # TASK-367: ActionTypeIndex (hash actionType, range occurredAt, KEYS_ONLY)
  # was removed for the same reason as on user_analytics - zero reads,
  # no caller, ~14k WRU/month of replicated writes.

  global_secondary_index {
    name            = "DayIndex"
    hash_key        = "dayKey"
    range_key       = "occurredAt"
    projection_type = "ALL"
  }

  ttl {
    attribute_name = "expirationTime"
    enabled        = true
  }

  tags = {
    Name        = "Moral Torture Machine Product Events"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Idempotent product funnel and referral analytics"
  }
}

# TASK-300.1/300.2/ADR-137/ADR-139: write-time aggregates for
# /admin/analytics/overview's purely-additive metrics (event/source/platform/
# language/timeZone/appVersion counts, platform-resolution breakdown, top
# dilemmas, mode/share/auth-prompt interaction breakdowns) and its
# identity-Set metrics (every funnel, D1/D7 retention, viral/variant/
# copy-experiment conversion), so the dashboard no longer needs a full Scan
# of user_analytics/product_events to compute them. One item per UTC
# calendar day (hash key only, no range key - unlike daily_moral_crime_votes
# this table never stores per-user rows), with a wide set of dynamically-
# named counter/Set attributes incremented via one UpdateItem ADD per
# event/batch-day at write time (backend_fastapi.py's
# track_analytics_event/ingest_analytics_events).
#
# PAY_PER_REQUEST, not provisioned (revised in TASK-300.2/ADR-139 from
# TASK-300.1/ADR-137's original 5 RCU/3 WCU choice): DynamoDB bills
# UpdateItem by the item's size *after* the write, not by the delta written,
# and every write for a given day lands on the same single item - so as
# TASK-300.2 adds dozens of identity-Set attributes alongside TASK-300.1's
# counters, this item's total size (and therefore the WCU a single write
# consumes) grows over the course of each day, and every write for "today"
# is inherently a single hot partition key regardless of overall traffic.
# A small fixed provisioned WCU number cannot safely absorb that combination
# without risking throttling (added retry latency on the very path this
# whole initiative exists to keep fast) on later writes each day, however
# generously chosen; on-demand is the correct tool for an unpredictable,
# per-item write size on a single hot key, not a workaround. Verified
# 2026-09-10 against current on-demand pricing (~$1.25 per million write
# request units, ~$0.25 per million read request units, us pricing used as
# a same-order-of-magnitude proxy since exact eu-west-1 figures were not
# published in the sources checked): at this table's actual traffic
# (currently a few hundred aggregate writes/day, a handful of admin
# dashboard reads/day), the realistic monthly cost is a few cents, not the
# dollars that would warrant a bigger design change. This is a deliberate,
# documented Free Tier exception per CLAUDE.md's cost-constraints process
# (on-demand has zero free-tier offset, unlike provisioned capacity) -
# revisit if this table's write volume or item size ever grows enough to
# make the cost material, by either provisioning capacity sized to the
# then-actual item size or splitting the wide per-day item into several
# smaller ones.
#
# TASK-366 did the split: each day is now 16 identity-hashed shard items
# (`<day>#00`..`<day>#15`) plus the legacy unsharded `<day>` item, merged
# back on read (backend_fastapi.py's _analytics_aggregate_key/
# _read_analytics_daily_aggregates). A replay of real September traffic
# measured 3-4.4x fewer WCU per event at current volume and 7.9x at ~20x
# volume, and it keeps each item far below the 400KB item-size cap the
# single wide item would have reached at roughly 900 daily identities.
resource "aws_dynamodb_table" "analytics_daily_aggregates" {
  name         = "${var.environment}-${var.stack_name}-analytics-daily-aggregates"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "dayKey"

  attribute {
    name = "dayKey"
    type = "S"
  }

  ttl {
    attribute_name = "expirationTime"
    enabled        = true
  }

  tags = {
    Name        = "Moral Torture Machine Analytics Daily Aggregates"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Write-time aggregate counters for the admin analytics dashboard"
  }
}

# TASK-368/ADR-157 (user decision, 2026-09-30): every application table is
# PAY_PER_REQUEST. The seven tables below were PROVISIONED inside the
# always-free 25/25 RCU/WCU pool, which made them free but put a hard
# throughput ceiling on each: Party Room's 5/5 tables topped out around 4-6
# concurrent rooms, and the 1/1 user/profile/Duel tables would throttle on
# any viral spike, both plausible at the Christmas gamebook launch
# (ADR-153). On-demand has no Free Tier offset; at September 2026 volume
# these seven tables consumed ~54k read and ~6k write units, about USD 0.01
# per month at this account's billed eu-west-1 rates (0.1415 per million
# read units, 0.705 per million write units). Guardrails: the account-wide
# 2 USD budget and kill switch (job-radar infra/guardrail.tf), and the per-table
# on_demand_throughput caps below, sized ~4-5x above an optimistic launch
# peak (~800 concurrent Party Room players) so they never throttle real
# traffic but bound what abuse can cost per hour. Kill switch: set
# billing_mode back to PROVISIONED with explicit capacities (AWS limits how
# often a table can switch modes per 24h).
locals {
  on_demand_max_read_request_units  = 1000
  on_demand_max_write_request_units = 200
}

# DynamoDB Table for authenticated Users, keyed by immutable Cognito sub.
# TASK-12: PITR is left disabled by default pending the per-domain retention
# decision in TASK-89, rather than copying the existing tables'
# enabled-everywhere default.
resource "aws_dynamodb_table" "users" {
  name         = "${var.environment}-${var.stack_name}-users"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "sub"
  on_demand_throughput {
    max_read_request_units  = local.on_demand_max_read_request_units
    max_write_request_units = local.on_demand_max_write_request_units
  }
  # TASK-253: authoritative, irreplaceable user data - same protection
  # already applied to aws_cognito_user_pool.users.
  deletion_protection_enabled = true

  attribute {
    name = "sub"
    type = "S"
  }

  # TASK-301: claim-lock rows (sub = "anon#<id>") carry ownerSub, but finding
  # every claim-lock for one account previously meant a full-table Scan
  # (_claimed_anonymous_ids) on every call - including GET /users/me/archetype
  # and /users/me/duel-stats, routine pages a logged-in user visits often, the
  # same architectural bug TASK-300/ADR-137 fixed for the admin dashboard.
  # This GSI is naturally sharded per account (one partition per ownerSub, a
  # handful of claim-lock rows each) rather than a single shared hot key.
  attribute {
    name = "ownerSub"
    type = "S"
  }

  global_secondary_index {
    name            = "OwnerSubIndex"
    hash_key        = "ownerSub"
    projection_type = "ALL"
  }

  tags = {
    Name        = "Moral Torture Machine Users"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Authenticated user records keyed by immutable Cognito sub"
  }
}

# TASK-28: shareable moral profiles. Owner is the anonymous_user_id
# (anonymous-first, per ADR-002), not the Cognito sub, so a profile can exist
# before any login. TASK-64 establishes a twelve-month inactivity limit;
# EventBridge backfills historic rows and DynamoDB TTL removes expired rows.
resource "aws_dynamodb_table" "moral_profiles" {
  name         = "${var.environment}-${var.stack_name}-moral-profiles"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "publicId"
  on_demand_throughput {
    max_read_request_units  = local.on_demand_max_read_request_units
    max_write_request_units = local.on_demand_max_write_request_units
  }
  # TASK-253: same reasoning as aws_dynamodb_table.users above.
  deletion_protection_enabled = true

  attribute {
    name = "publicId"
    type = "S"
  }

  attribute {
    name = "ownerAnonymousUserId"
    type = "S"
  }

  attribute {
    name = "createdAt"
    type = "N"
  }

  global_secondary_index {
    name            = "OwnerIndex"
    hash_key        = "ownerAnonymousUserId"
    range_key       = "createdAt"
    projection_type = "ALL"
  }

  ttl {
    attribute_name = "expirationTime"
    enabled        = true
  }

  tags = {
    Name        = "Moral Torture Machine Moral Profiles"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Persistent shareable moral archetype profiles keyed by a non-enumerable publicId"
  }
}

# TASK-34: a Moral Duel challenge. challengeToken is a non-enumerable random
# token (never the DB key of anything guessable). TTL removes abandoned
# challenges that nobody ever joined/completed.
resource "aws_dynamodb_table" "challenges" {
  name         = "${var.environment}-${var.stack_name}-challenges"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "challengeToken"
  on_demand_throughput {
    max_read_request_units  = local.on_demand_max_read_request_units
    max_write_request_units = local.on_demand_max_write_request_units
  }

  attribute {
    name = "challengeToken"
    type = "S"
  }

  ttl {
    attribute_name = "expirationTime"
    enabled        = true
  }

  tags = {
    Name        = "Moral Torture Machine Challenges"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Moral Duel challenge state with TTL for abandoned challenges"
  }
}

# TASK-34: one row per participant (creator/invitee) per challenge. Answers
# and the derived profile are only attached once a participant submits, and
# are never returned to the other participant before the challenge is
# completed (enforced in application code, not by this schema).
resource "aws_dynamodb_table" "challenge_participants" {
  name         = "${var.environment}-${var.stack_name}-challenge-participants"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "challengeToken"
  range_key    = "role"
  on_demand_throughput {
    max_read_request_units  = local.on_demand_max_read_request_units
    max_write_request_units = local.on_demand_max_write_request_units
  }

  attribute {
    name = "challengeToken"
    type = "S"
  }

  attribute {
    name = "role"
    type = "S"
  }

  attribute {
    name = "anonymousUserId"
    type = "S"
  }

  attribute {
    name = "submittedAt"
    type = "N"
  }

  # TASK-177.4: lets the /account "My Profile" redesign list a caller's own
  # Duel history (as creator or invitee) without a table Scan on every page
  # view - same OwnerIndex-style pattern already used by moral_profiles.
  # submittedAt exists on every participant row (set at creation for the
  # creator, at actual submission for the invitee), so it works as a recency
  # key even though it does not by itself mean "challenge completed" - the
  # reader still checks challenges_table.status.
  global_secondary_index {
    name            = "ParticipantIndex"
    hash_key        = "anonymousUserId"
    range_key       = "submittedAt"
    projection_type = "ALL"
  }

  ttl {
    attribute_name = "expirationTime"
    enabled        = true
  }

  tags = {
    Name        = "Moral Torture Machine Challenge Participants"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Per-participant Moral Duel state where role is creator or invitee"
  }
}

# TASK-46/47: Party Room (ADR-050 - HTTP polling, not API Gateway WebSocket).
# A room is a short-lived, same-session activity, so a much shorter TTL than
# Duel challenges (backend PARTY_ROOM_TTL_SECONDS = 6h) is appropriate.
resource "aws_dynamodb_table" "party_rooms" {
  name = "${var.environment}-${var.stack_name}-party-rooms"
  # Every participant polls this table (1.5s while voting, 3s otherwise), so
  # its load scales with concurrent players. It throttled at 1/1 (TASK-191)
  # and topped out around 4-6 concurrent rooms at 5/5 (TASK-368), hence
  # on-demand - see the note above aws_dynamodb_table.users.
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "roomCode"
  on_demand_throughput {
    max_read_request_units  = local.on_demand_max_read_request_units
    max_write_request_units = local.on_demand_max_write_request_units
  }

  attribute {
    name = "roomCode"
    type = "S"
  }

  ttl {
    attribute_name = "expirationTime"
    enabled        = true
  }

  tags = {
    Name        = "Moral Torture Machine Party Rooms"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Party Room lifecycle state with TTL for abandoned rooms"
  }
}

# One row per participant per room, holding their per-round votes in a
# nested map (see PARTY_ROOM_* logic in backend_fastapi.py).
resource "aws_dynamodb_table" "party_participants" {
  name = "${var.environment}-${var.stack_name}-party-participants"
  # Same polling load as party_rooms above, plus a full roster Query per poll
  # outside the voting phase, so cost per room grows with players squared.
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "roomCode"
  range_key    = "participantId"
  on_demand_throughput {
    max_read_request_units  = local.on_demand_max_read_request_units
    max_write_request_units = local.on_demand_max_write_request_units
  }

  attribute {
    name = "roomCode"
    type = "S"
  }

  attribute {
    name = "participantId"
    type = "S"
  }

  ttl {
    attribute_name = "expirationTime"
    enabled        = true
  }

  tags = {
    Name        = "Moral Torture Machine Party Participants"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Per-participant Party Room presence and per-round votes"
  }
}

# TASK-42/43: one private, anonymous-first vote plus one public aggregate per
# global Daily Moral Crime window. A conditional transaction writes the two
# rows together, so repeat requests cannot inflate the aggregate. The GSI is
# solely for export/account-deletion across a caller's claimed installations;
# it never contains the aggregate row and its values are never public.
#
# TASK-368: on-demand (was 5/5, then 2/2 in TASK-365). Every vote for the
# day increments the same aggregate row, and Daily push reminders
# (TASK-275/TASK-45) would make votes arrive in synchronized bursts - the
# pattern a fixed provisioned number handles worst.
resource "aws_dynamodb_table" "daily_moral_crime_votes" {
  name         = "${var.environment}-${var.stack_name}-daily-moral-crime-votes"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "dayKey"
  range_key    = "entryKey"
  on_demand_throughput {
    max_read_request_units  = local.on_demand_max_read_request_units
    max_write_request_units = local.on_demand_max_write_request_units
  }

  attribute {
    name = "dayKey"
    type = "S"
  }

  attribute {
    name = "entryKey"
    type = "S"
  }

  attribute {
    name = "anonymousUserId"
    type = "S"
  }

  global_secondary_index {
    name               = "AnonymousUserIndex"
    hash_key           = "anonymousUserId"
    range_key          = "dayKey"
    projection_type    = "INCLUDE"
    non_key_attributes = ["choice", "dilemmaBaseId", "createdAt"]
  }

  ttl {
    attribute_name = "expirationTime"
    enabled        = true
  }

  tags = {
    Name        = "Moral Torture Machine Daily Moral Crime Votes"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Anonymous Daily participation and aggregate reveal - retained for 90 days"
  }
}

# TASK-104/129: persisted twin of the ops_alerts email (ADR-045/observability.tf) -
# one item per notification actually sent, so past alerts can be found and
# triaged in bulk (see the ops-alerts-sweep skill) instead of only ever
# existing as an email in the owner's inbox. alertId is a random token, not a
# natural key, since several distinct alerts can share the same
# (statusCode, pathSignature) coalescing signature over time. TTL keeps this a
# recent-history audit trail rather than permanent storage.
# TASK-274: shared subscription store for both push channels - `channel`
# ('web_push'|'fcm') distinguishes the record shape so TASK-275 (web) and
# TASK-45 (native Android) reuse the same table instead of two separate
# ones. subscriptionId is a deterministic hash of the device's own endpoint/
# token (see _push_subscription_id in backend_fastapi.py), so re-subscribing
# the same device overwrites its own row rather than accumulating
# duplicates; anonymousUserId as the partition key lets one identity have
# several rows (one per device) that a single send fans out to.
resource "aws_dynamodb_table" "push_subscriptions" {
  name = "${var.environment}-${var.stack_name}-push-subscriptions"
  # TASK-282: PAY_PER_REQUEST, not PROVISIONED - real traffic today is near
  # zero (send_push_notification has no real caller yet per TASK-274's own
  # scope note), so this table's request cost rounds to $0/month either way;
  # switching it frees its 1/1 RCU/WCU of Free Tier headroom for a table
  # that actually needs guaranteed-free provisioned capacity, unlike
  # party_rooms/party_participants (ADR-118 already measured and tuned their
  # real polling read cost and deliberately kept them provisioned).
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "anonymousUserId"
  range_key    = "subscriptionId"
  # Same reasoning as TASK-253 (aws_dynamodb_table.moral_profiles/users):
  # this holds real opt-in state, not disposable cache data.
  deletion_protection_enabled = true

  attribute {
    name = "anonymousUserId"
    type = "S"
  }

  attribute {
    name = "subscriptionId"
    type = "S"
  }

  ttl {
    attribute_name = "expirationTime"
    enabled        = true
  }

  tags = {
    Name        = "Moral Torture Machine Push Subscriptions"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Web Push and native FCM device registrations"
  }
}

resource "aws_dynamodb_table" "gamebook_waitlist" {
  name = "${var.environment}-${var.stack_name}-gamebook-waitlist"
  # TASK-282: PAY_PER_REQUEST - same reasoning as push_subscriptions just
  # above (near-zero real traffic today, so request cost rounds to $0/month
  # either way; freeing this table's 1/1 RCU/WCU restores Free Tier
  # headroom).
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "email"

  attribute {
    name = "email"
    type = "S"
  }

  # TASK-281: deliberately no TTL, unlike push_subscriptions/ops_error_alerts -
  # a demand-validation waitlist signup must survive until the smoke test
  # concludes and every entry has been contacted, not expire like disposable
  # device/error data.
  deletion_protection_enabled = true

  tags = {
    Name        = "Moral Torture Machine Gamebook Waitlist"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Physical gamebook demand-validation Early Bird email waitlist"
  }
}

resource "aws_dynamodb_table" "ops_error_alerts" {
  name = "${var.environment}-${var.stack_name}-ops-error-alerts"
  # TASK-282: PAY_PER_REQUEST - same reasoning as push_subscriptions/
  # gamebook_waitlist above. Written only on a 4xx/5xx response and read
  # only by the occasional ops-alerts-sweep scan/admin lookup, not a
  # per-request hot path, so real volume stays low enough that request cost
  # rounds to $0/month either way; freeing this table's 1/1 RCU/WCU restores
  # Free Tier headroom.
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "alertId"

  attribute {
    name = "alertId"
    type = "S"
  }

  ttl {
    attribute_name = "expirationTime"
    enabled        = true
  }

  tags = {
    Name        = "Moral Torture Machine Ops Error Alerts"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Persisted 4xx/5xx alert history with TTL for offline triage"
  }
}

# SSM Parameter for Groq API Key (migrato da Secrets Manager - risparmio $0.40/mese)
# Se già creato via CLI, importare con:
# terraform import aws_ssm_parameter.groq_api_key /prod/moral-torture-machine/groq-api-key
resource "aws_ssm_parameter" "groq_api_key" {
  name        = "/${var.environment}/${var.stack_name}/groq-api-key"
  description = "Groq API Key for AI-generated dilemmas"
  type        = "SecureString"
  value       = var.groq_api_key

  tags = {
    Name        = "Moral Torture Machine Groq API Key"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }

  lifecycle {
    ignore_changes = [value]
  }
}

# Preserve the existing Standard SecureString value without exposing it or using
# it for authorization. The physical name is retained to avoid replacing the
# live secret during this authentication migration.
moved {
  from = aws_ssm_parameter.analytics_admin_key
  to   = aws_ssm_parameter.analytics_fingerprint_pepper
}

# TASK-274: raw base64url P-256 private scalar for VAPID (Web Push, RFC
# 8292), not a PEM. Generate with:
#   python -c "from py_vapid import Vapid02 as Vapid; from py_vapid.utils import b64urlencode, num_to_bytes; v = Vapid(); v.generate_keys(); print(b64urlencode(num_to_bytes(v.private_key.private_numbers().private_value, 32)))"
# Same out-of-band update pattern as aws_ssm_parameter.groq_api_key: the
# deploy workflow overwrites the real value via `aws ssm put-parameter`
# before `terraform apply`, so this resource's own value is never the
# source of truth for the live key.
resource "aws_ssm_parameter" "vapid_private_key" {
  name        = "/${var.environment}/${var.stack_name}/vapid-private-key"
  description = "VAPID private key (raw base64url P-256 scalar) for Web Push"
  type        = "SecureString"
  value       = var.vapid_private_key

  tags = {
    Name        = "Moral Torture Machine VAPID Private Key"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }

  lifecycle {
    ignore_changes = [value]
  }
}

resource "aws_ssm_parameter" "analytics_fingerprint_pepper" {
  name        = "/${var.environment}/${var.stack_name}/analytics-admin-key"
  description = "Internal HMAC pepper for analytics network pseudonyms"
  type        = "SecureString"
  value       = "MANAGED_OUT_OF_BAND"

  tags = {
    Name        = "Moral Torture Machine Analytics Fingerprint Pepper"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }

  lifecycle {
    ignore_changes = [value]
  }
}

# Production-only authentication. End-user sign-in supports Google and native
# Cognito email+password (TASK-227), both through the same Cognito managed
# login page (no forced identity_provider param -> the hosted UI itself shows
# the email/password form plus the Google button, so the app only needs one
# generic "Sign in" entry point). Web and Android use separate public app
# clients with authorization-code flow and PKCE.
resource "aws_cognito_user_pool" "users" {
  name                     = "${var.environment}-${var.stack_name}-users"
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]
  mfa_configuration        = "OFF"
  deletion_protection      = "ACTIVE"
  user_pool_tier           = "ESSENTIALS"

  # Cognito's own built-in mailer (no SES setup, zero extra cost) sends the
  # sign-up verification and forgot-password codes that email+password now
  # relies on. It is capped at 50 emails/day pool-wide (TASK-227) - fine at
  # current signup volume; see TASK-240 to move to SES if that cap is ever hit.
  email_configuration {
    email_sending_account = "COGNITO_DEFAULT"
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  schema {
    attribute_data_type = "String"
    mutable             = true
    name                = "email"
    required            = true

    string_attribute_constraints {
      min_length = 5
      max_length = 320
    }
  }

  schema {
    attribute_data_type = "String"
    mutable             = true
    name                = "name"
    required            = false

    string_attribute_constraints {
      min_length = 1
      max_length = 120
    }
  }

  tags = {
    Name        = "Moral Torture Machine Users"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Purpose     = "Progressive web and native authentication"
  }

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_cognito_identity_provider" "google" {
  user_pool_id  = aws_cognito_user_pool.users.id
  provider_name = "Google"
  provider_type = "Google"

  provider_details = {
    authorize_scopes = "openid email profile"
    client_id        = var.google_oauth_client_id
    client_secret    = var.google_oauth_client_secret
  }

  attribute_mapping = {
    email    = "email"
    name     = "name"
    username = "sub"
  }
}

resource "aws_cognito_user_pool_client" "web" {
  name                                 = "${var.environment}-${var.stack_name}-web"
  user_pool_id                         = aws_cognito_user_pool.users.id
  generate_secret                      = false
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]
  supported_identity_providers         = ["COGNITO", aws_cognito_identity_provider.google.provider_name]
  callback_urls = [
    "https://moraltorturemachine.com/auth/callback",
    "https://www.moraltorturemachine.com/auth/callback",
    "http://localhost:5173/auth/callback"
  ]
  logout_urls = [
    "https://moraltorturemachine.com/",
    "https://www.moraltorturemachine.com/",
    "http://localhost:5173/"
  ]
  default_redirect_uri          = "https://moraltorturemachine.com/auth/callback"
  access_token_validity         = 1
  id_token_validity             = 1
  refresh_token_validity        = 30
  enable_token_revocation       = true
  prevent_user_existence_errors = "ENABLED"
  explicit_auth_flows           = ["ALLOW_REFRESH_TOKEN_AUTH"]
  read_attributes               = ["email", "email_verified", "name"]
  write_attributes              = ["email", "name"]

  token_validity_units {
    access_token  = "hours"
    id_token      = "hours"
    refresh_token = "days"
  }
}

resource "aws_cognito_user_pool_client" "android" {
  name                                 = "${var.environment}-${var.stack_name}-android"
  user_pool_id                         = aws_cognito_user_pool.users.id
  generate_secret                      = false
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]
  supported_identity_providers         = ["COGNITO", aws_cognito_identity_provider.google.provider_name]
  callback_urls                        = ["moraltorturemachine://auth/callback"]
  logout_urls                          = ["moraltorturemachine://auth/logout"]
  default_redirect_uri                 = "moraltorturemachine://auth/callback"
  access_token_validity                = 1
  id_token_validity                    = 1
  refresh_token_validity               = 30
  enable_token_revocation              = true
  prevent_user_existence_errors        = "ENABLED"
  explicit_auth_flows                  = ["ALLOW_REFRESH_TOKEN_AUTH"]
  read_attributes                      = ["email", "email_verified", "name"]
  write_attributes                     = ["email", "name"]

  token_validity_units {
    access_token  = "hours"
    id_token      = "hours"
    refresh_token = "days"
  }
}

# managed_login_version = 2 (Managed Login). Requires a branding style per
# app client (aws_cognito_managed_login_branding below) or /login returns
# 403 "Login pages unavailable" - see ADR-115/ADR-116 in decision-1.
resource "aws_cognito_user_pool_domain" "auth" {
  domain                = "moral-torture-machine-${data.aws_caller_identity.current.account_id}"
  user_pool_id          = aws_cognito_user_pool.users.id
  managed_login_version = 2
}

# Dark/horror-theme branding matching frontend/src/styles/horrorTheme.css's
# tokens. Built by taking the real settings_all Cognito generated for
# use_cognito_provided_values = true (pulled from prod state) and only
# overriding darkMode color leaves + flattening border radii to 0 (this
# app uses square corners everywhere) - every other key/structure is left
# exactly as AWS's own schema produced it, so this can't drift from a
# valid document. colorSchemeMode is forced to DARK (not DYNAMIC) because
# the app itself never offers a light theme.
locals {
  cognito_branding_settings = {
    categories = {
      auth = {
        authMethodOrder = [
          [
            { display = "BUTTON", type = "FEDERATED" },
            { display = "INPUT", type = "USERNAME_PASSWORD" },
          ],
        ]
        federation = {
          interfaceStyle = "BUTTON_LIST"
          order          = []
        }
      }
      form = {
        displayGraphics  = true
        instructions     = { enabled = false }
        languageSelector = { enabled = false }
        location = {
          horizontal = "CENTER"
          vertical   = "CENTER"
        }
        sessionTimerDisplay = "NONE"
      }
      global = {
        colorSchemeMode = "DARK"
        pageFooter      = { enabled = false }
        pageHeader      = { enabled = false }
        spacingDensity  = "REGULAR"
      }
      signUp = {
        acceptanceElements = [
          { enforcement = "NONE", textKey = "en" },
        ]
      }
    }
    componentClasses = {
      buttons = { borderRadius = 0 }
      divider = {
        darkMode  = { borderColor = "3a3a3aff" }
        lightMode = { borderColor = "ebebf0ff" }
      }
      dropDown = {
        borderRadius = 0
        darkMode = {
          defaults = { itemBackgroundColor = "242424ff" }
          hover = {
            itemBackgroundColor = "2d2d2dff"
            itemBorderColor     = "3a3a3aff"
            itemTextColor       = "ffffffff"
          }
          match = {
            itemBackgroundColor = "4a1a1aff"
            itemTextColor       = "ce7e7eff"
          }
        }
        lightMode = {
          defaults = { itemBackgroundColor = "ffffffff" }
          hover = {
            itemBackgroundColor = "f4f4f4ff"
            itemBorderColor     = "7d8998ff"
            itemTextColor       = "000716ff"
          }
          match = {
            itemBackgroundColor = "414d5cff"
            itemTextColor       = "0972d3ff"
          }
        }
      }
      focusState = {
        darkMode  = { borderColor = "ce7e7eff" }
        lightMode = { borderColor = "0972d3ff" }
      }
      idpButtons = {
        icons = { enabled = true }
      }
      input = {
        borderRadius = 0
        darkMode = {
          defaults = {
            backgroundColor = "242424ff"
            borderColor     = "3a3a3aff"
          }
          placeholderColor = "8a8a8aff"
        }
        lightMode = {
          defaults = {
            backgroundColor = "ffffffff"
            borderColor     = "7d8998ff"
          }
          placeholderColor = "5f6b7aff"
        }
      }
      inputDescription = {
        darkMode  = { textColor = "8a8a8aff" }
        lightMode = { textColor = "5f6b7aff" }
      }
      inputLabel = {
        darkMode  = { textColor = "c5c5c5ff" }
        lightMode = { textColor = "000716ff" }
      }
      link = {
        darkMode = {
          defaults = { textColor = "ce7e7eff" }
          hover    = { textColor = "d99a9aff" }
        }
        lightMode = {
          defaults = { textColor = "0972d3ff" }
          hover    = { textColor = "033160ff" }
        }
      }
      optionControls = {
        darkMode = {
          defaults = {
            backgroundColor = "242424ff"
            borderColor     = "3a3a3aff"
          }
          selected = {
            backgroundColor = "4a1a1aff"
            foregroundColor = "ffffffff"
          }
        }
        lightMode = {
          defaults = {
            backgroundColor = "ffffffff"
            borderColor     = "7d8998ff"
          }
          selected = {
            backgroundColor = "0972d3ff"
            foregroundColor = "ffffffff"
          }
        }
      }
      statusIndicator = {
        darkMode = {
          error   = { backgroundColor = "1a0000ff", borderColor = "eb6f6fff", indicatorColor = "eb6f6fff" }
          pending = { indicatorColor = "AAAAAAAA" }
          success = { backgroundColor = "001a02ff", borderColor = "29ad32ff", indicatorColor = "29ad32ff" }
          warning = { backgroundColor = "1d1906ff", borderColor = "e0ca57ff", indicatorColor = "e0ca57ff" }
        }
        lightMode = {
          error   = { backgroundColor = "fff7f7ff", borderColor = "d91515ff", indicatorColor = "d91515ff" }
          pending = { indicatorColor = "AAAAAAAA" }
          success = { backgroundColor = "f2fcf3ff", borderColor = "037f0cff", indicatorColor = "037f0cff" }
          warning = { backgroundColor = "fffce9ff", borderColor = "8d6605ff", indicatorColor = "8d6605ff" }
        }
      }
    }
    components = {
      alert = {
        borderRadius = 0
        darkMode     = { error = { backgroundColor = "1a0000ff", borderColor = "eb6f6fff" } }
        lightMode    = { error = { backgroundColor = "fff7f7ff", borderColor = "d91515ff" } }
      }
      favicon = {
        enabledTypes = ["ICO", "SVG"]
      }
      form = {
        backgroundImage = { enabled = false }
        borderRadius    = 0
        darkMode = {
          backgroundColor = "1a1a1aff"
          borderColor     = "3a3a3aff"
        }
        lightMode = {
          backgroundColor = "ffffffff"
          borderColor     = "c6c6cdff"
        }
        logo = {
          enabled       = true
          formInclusion = "IN"
          location      = "CENTER"
          position      = "TOP"
        }
      }
      idpButton = {
        custom = {}
        standard = {
          darkMode = {
            active   = { backgroundColor = "1a1a1aff", borderColor = "ce7e7eff", textColor = "ffffffff" }
            defaults = { backgroundColor = "242424ff", borderColor = "3a3a3aff", textColor = "c5c5c5ff" }
            hover    = { backgroundColor = "2d2d2dff", borderColor = "ce7e7eff", textColor = "ffffffff" }
          }
          lightMode = {
            active   = { backgroundColor = "d3e7f9ff", borderColor = "033160ff", textColor = "033160ff" }
            defaults = { backgroundColor = "ffffffff", borderColor = "424650ff", textColor = "424650ff" }
            hover    = { backgroundColor = "f2f8fdff", borderColor = "033160ff", textColor = "033160ff" }
          }
        }
      }
      pageBackground = {
        darkMode  = { color = "121212ff" }
        image     = { enabled = true }
        lightMode = { color = "ffffffff" }
      }
      pageFooter = {
        backgroundImage = { enabled = false }
        darkMode        = { background = { color = "1a1a1aff" }, borderColor = "3a3a3aff" }
        lightMode       = { background = { color = "fafafaff" }, borderColor = "d5dbdbff" }
        logo            = { enabled = false, location = "START" }
      }
      pageHeader = {
        backgroundImage = { enabled = false }
        darkMode        = { background = { color = "1a1a1aff" }, borderColor = "3a3a3aff" }
        lightMode       = { background = { color = "fafafaff" }, borderColor = "d5dbdbff" }
        logo            = { enabled = false, location = "START" }
      }
      pageText = {
        darkMode  = { bodyColor = "c5c5c5ff", descriptionColor = "c5c5c5ff", headingColor = "ffffffff" }
        lightMode = { bodyColor = "414d5cff", descriptionColor = "414d5cff", headingColor = "000716ff" }
      }
      phoneNumberSelector = { displayType = "TEXT" }
      primaryButton = {
        darkMode = {
          active   = { backgroundColor = "5a2020ff", textColor = "ffffffff" }
          defaults = { backgroundColor = "4a1a1aff", textColor = "ffffffff" }
          disabled = { backgroundColor = "3a3a3aff", borderColor = "3a3a3aff" }
          hover    = { backgroundColor = "5a2020ff", textColor = "ffffffff" }
        }
        lightMode = {
          active   = { backgroundColor = "033160ff", textColor = "ffffffff" }
          defaults = { backgroundColor = "0972d3ff", textColor = "ffffffff" }
          disabled = { backgroundColor = "ffffffff", borderColor = "ffffffff" }
          hover    = { backgroundColor = "033160ff", textColor = "ffffffff" }
        }
      }
      secondaryButton = {
        darkMode = {
          active   = { backgroundColor = "2d2d2dff", borderColor = "ce7e7eff", textColor = "ffffffff" }
          defaults = { backgroundColor = "1a1a1aff", borderColor = "3a3a3aff", textColor = "c5c5c5ff" }
          hover    = { backgroundColor = "242424ff", borderColor = "ce7e7eff", textColor = "ffffffff" }
        }
        lightMode = {
          active   = { backgroundColor = "d3e7f9ff", borderColor = "033160ff", textColor = "033160ff" }
          defaults = { backgroundColor = "ffffffff", borderColor = "0972d3ff", textColor = "0972d3ff" }
          hover    = { backgroundColor = "f2f8fdff", borderColor = "033160ff", textColor = "033160ff" }
        }
      }
    }
  }
}

resource "aws_cognito_managed_login_branding" "web" {
  user_pool_id = aws_cognito_user_pool.users.id
  client_id    = aws_cognito_user_pool_client.web.id
  settings     = jsonencode(local.cognito_branding_settings)

  # Reuses the app's own icon (frontend/public/favicon-512x512.png) rather
  # than a separate logo asset, and a purpose-made dark vignette/scar texture
  # (assets/cognito-login-background.svg) instead of AWS's generic default -
  # both DARK-only since colorSchemeMode never renders LIGHT here.
  asset {
    category   = "FORM_LOGO"
    color_mode = "DARK"
    extension  = "PNG"
    bytes      = filebase64("${path.module}/../../frontend/public/favicon-512x512.png")
  }

  asset {
    category   = "PAGE_BACKGROUND"
    color_mode = "DARK"
    extension  = "SVG"
    bytes      = filebase64("${path.module}/assets/cognito-login-background.svg")
  }
}

resource "aws_cognito_managed_login_branding" "android" {
  user_pool_id = aws_cognito_user_pool.users.id
  client_id    = aws_cognito_user_pool_client.android.id
  settings     = jsonencode(local.cognito_branding_settings)

  asset {
    category   = "FORM_LOGO"
    color_mode = "DARK"
    extension  = "PNG"
    bytes      = filebase64("${path.module}/../../frontend/public/favicon-512x512.png")
  }

  asset {
    category   = "PAGE_BACKGROUND"
    color_mode = "DARK"
    extension  = "SVG"
    bytes      = filebase64("${path.module}/assets/cognito-login-background.svg")
  }
}

resource "aws_cognito_user_group" "admins" {
  name         = "admins"
  user_pool_id = aws_cognito_user_pool.users.id
  description  = "Moral Torture Machine administrators"
  precedence   = 1
}

# IAM Role for Lambda
resource "aws_iam_role" "lambda_role" {
  name                 = "${var.stack_name}-lambda-role"
  permissions_boundary = aws_iam_policy.workload_boundary.arn

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })

  tags = {
    Name        = "Moral Torture Machine Lambda Role"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_role_policy_attachment" "lambda_basic_execution" {
  role       = aws_iam_role.lambda_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy" "lambda_permissions" {
  name = "dynamodb-access"
  role = aws_iam_role.lambda_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "dynamodb:PutItem",
          "dynamodb:GetItem",
          "dynamodb:BatchGetItem",
          "dynamodb:UpdateItem",
          "dynamodb:DeleteItem",
          "dynamodb:BatchWriteItem",
          "dynamodb:TransactWriteItems",
          "dynamodb:Scan",
          "dynamodb:Query"
        ]
        Resource = [
          aws_dynamodb_table.dilemmas.arn,
          "${aws_dynamodb_table.dilemmas.arn}/index/*",
          aws_dynamodb_table.user_analytics.arn,
          "${aws_dynamodb_table.user_analytics.arn}/index/*",
          aws_dynamodb_table.product_events.arn,
          "${aws_dynamodb_table.product_events.arn}/index/*",
          aws_dynamodb_table.analytics_daily_aggregates.arn,
          aws_dynamodb_table.users.arn,
          "${aws_dynamodb_table.users.arn}/index/*",
          aws_dynamodb_table.moral_profiles.arn,
          "${aws_dynamodb_table.moral_profiles.arn}/index/*",
          aws_dynamodb_table.challenges.arn,
          aws_dynamodb_table.challenge_participants.arn,
          "${aws_dynamodb_table.challenge_participants.arn}/index/*",
          aws_dynamodb_table.party_rooms.arn,
          aws_dynamodb_table.party_participants.arn,
          aws_dynamodb_table.daily_moral_crime_votes.arn,
          "${aws_dynamodb_table.daily_moral_crime_votes.arn}/index/*",
          aws_dynamodb_table.ops_error_alerts.arn,
          aws_dynamodb_table.push_subscriptions.arn,
          aws_dynamodb_table.gamebook_waitlist.arn
        ]
      },
      {
        Effect = "Allow"
        Action = ["dynamodb:DescribeTable"]
        Resource = [
          aws_dynamodb_table.dilemmas.arn,
          aws_dynamodb_table.user_analytics.arn,
          aws_dynamodb_table.product_events.arn,
          aws_dynamodb_table.analytics_daily_aggregates.arn,
          aws_dynamodb_table.users.arn,
          aws_dynamodb_table.moral_profiles.arn,
          aws_dynamodb_table.challenges.arn,
          aws_dynamodb_table.challenge_participants.arn,
          aws_dynamodb_table.party_rooms.arn,
          aws_dynamodb_table.party_participants.arn,
          aws_dynamodb_table.daily_moral_crime_votes.arn,
          aws_dynamodb_table.ops_error_alerts.arn,
          aws_dynamodb_table.push_subscriptions.arn,
          aws_dynamodb_table.gamebook_waitlist.arn
        ]
      },
      {
        Effect = "Allow"
        Action = ["ssm:GetParameter"]
        Resource = [
          aws_ssm_parameter.groq_api_key.arn,
          aws_ssm_parameter.analytics_fingerprint_pepper.arn,
          aws_ssm_parameter.vapid_private_key.arn
        ]
      },
      {
        # TASK-15.1/TASK-64: authenticated deletion and the daily retention
        # sweep must verify then remove only the corresponding Cognito user.
        Effect = "Allow"
        Action = [
          "cognito-idp:AdminGetUser",
          "cognito-idp:AdminDeleteUser"
        ]
        Resource = [aws_cognito_user_pool.users.arn]
      },
      {
        # TASK-104: the API emails the existing ops_alerts topic on every
        # 4xx/5xx response, reusing the same topic the CloudWatch alarms and
        # budget notifications already post to (ADR-031).
        Effect   = "Allow"
        Action   = ["sns:Publish"]
        Resource = [aws_sns_topic.ops_alerts.arn]
      },
      {
        # TASK-30/113/ADR-076: write-only, scoped to a single prefix on the
        # existing frontend bucket (frontend/terraform) - the pre-rendered
        # bot-only OG snapshot for a newly created profile, never anything
        # else in that bucket. Cross-stack by naming convention (same
        # environment/stack_name formula both Terraform roots use), not a
        # remote-state reference.
        Effect = "Allow"
        Action = ["s3:PutObject", "s3:DeleteObject"]
        Resource = [
          "arn:aws:s3:::${var.environment}-${var.stack_name}-frontend/og/profiles/*"
        ]
      }
    ]
  })
}

# TASK-15.1/TASK-64: the retention worker needs a smaller permission set than
# the public API Lambda. Keeping the scheduled cascade separate prevents a
# timer-triggered function from reading dilemmas, calling Groq, or publishing
# operational alerts.
resource "aws_iam_role" "retention_sweep_role" {
  name                 = "${var.stack_name}-retention-sweep-role"
  permissions_boundary = aws_iam_policy.workload_boundary.arn

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })

  tags = {
    Name        = "Moral Torture Machine Retention Sweep Role"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_role_policy" "retention_sweep_permissions" {
  name = "retention-sweep-data-lifecycle"
  role = aws_iam_role.retention_sweep_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "dynamodb:GetItem",
          "dynamodb:UpdateItem",
          "dynamodb:DeleteItem",
          "dynamodb:Scan",
          "dynamodb:Query"
        ]
        Resource = [
          aws_dynamodb_table.user_analytics.arn,
          aws_dynamodb_table.product_events.arn,
          "${aws_dynamodb_table.product_events.arn}/index/*",
          aws_dynamodb_table.users.arn,
          "${aws_dynamodb_table.users.arn}/index/*",
          aws_dynamodb_table.moral_profiles.arn,
          "${aws_dynamodb_table.moral_profiles.arn}/index/*",
          aws_dynamodb_table.challenges.arn,
          aws_dynamodb_table.challenge_participants.arn,
          aws_dynamodb_table.party_rooms.arn,
          aws_dynamodb_table.party_participants.arn,
          aws_dynamodb_table.daily_moral_crime_votes.arn,
          "${aws_dynamodb_table.daily_moral_crime_votes.arn}/index/*",
        ]
      },
      {
        # Only historic account rows without cognitoUsername need this lookup;
        # all new rows use their stored immutable Cognito username directly.
        Effect = "Allow"
        Action = [
          "cognito-idp:ListUsers",
          "cognito-idp:AdminDeleteUser"
        ]
        Resource = [aws_cognito_user_pool.users.arn]
      },
      {
        # Terraform pre-creates this group, so the worker needs no wildcard
        # CreateLogGroup permission from AWSLambdaBasicExecutionRole.
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents"
        ]
        Resource = ["${aws_cloudwatch_log_group.retention_sweep_logs.arn}:*"]
      },
      {
        # Link previews of deleted profiles (TASK-398).
        Effect   = "Allow"
        Action   = ["s3:DeleteObject"]
        Resource = ["arn:aws:s3:::${var.environment}-${var.stack_name}-frontend/og/profiles/*"]
      }
    ]
  })
}

# CloudWatch Log Group for Lambda
resource "aws_cloudwatch_log_group" "lambda_logs" {
  name              = "/aws/lambda/${var.stack_name}-api"
  retention_in_days = var.log_retention_days

  tags = {
    Name        = "Moral Torture Machine Lambda Logs"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

# Lambda Function
resource "aws_lambda_function" "api" {
  function_name    = "${var.stack_name}-api"
  filename         = "${path.module}/../lambda_function.zip"
  source_code_hash = filebase64sha256("${path.module}/../lambda_function.zip")
  handler          = "backend_fastapi.handler"
  runtime          = "python3.11"
  role             = aws_iam_role.lambda_role.arn
  timeout          = 30
  memory_size      = 512

  environment {
    variables = {
      DYNAMODB_TABLE                        = aws_dynamodb_table.dilemmas.name
      ANALYTICS_TABLE                       = aws_dynamodb_table.user_analytics.name
      PRODUCT_EVENTS_TABLE                  = aws_dynamodb_table.product_events.name
      ANALYTICS_DAILY_AGGREGATES_TABLE      = aws_dynamodb_table.analytics_daily_aggregates.name
      USERS_TABLE                           = aws_dynamodb_table.users.name
      MORAL_PROFILES_TABLE                  = aws_dynamodb_table.moral_profiles.name
      CHALLENGES_TABLE                      = aws_dynamodb_table.challenges.name
      CHALLENGE_PARTICIPANTS_TABLE          = aws_dynamodb_table.challenge_participants.name
      PARTY_ROOMS_TABLE                     = aws_dynamodb_table.party_rooms.name
      PARTY_PARTICIPANTS_TABLE              = aws_dynamodb_table.party_participants.name
      DAILY_MORAL_CRIME_VOTES_TABLE         = aws_dynamodb_table.daily_moral_crime_votes.name
      OPS_ERROR_ALERTS_TABLE                = aws_dynamodb_table.ops_error_alerts.name
      PUSH_SUBSCRIPTIONS_TABLE              = aws_dynamodb_table.push_subscriptions.name
      GAMEBOOK_WAITLIST_TABLE               = aws_dynamodb_table.gamebook_waitlist.name
      GROQ_API_KEY_SSM_NAME                 = aws_ssm_parameter.groq_api_key.name
      ANALYTICS_FINGERPRINT_SECRET_SSM_NAME = aws_ssm_parameter.analytics_fingerprint_pepper.name
      VAPID_PRIVATE_KEY_SSM_NAME            = aws_ssm_parameter.vapid_private_key.name
      VAPID_SUBJECT                         = "mailto:tommasobersani@gmail.com"
      # TASK-45 sets this once it creates the Firebase project and its SSM
      # SecureString; empty until then, and get_fcm_service_account() raises
      # a clear 503 instead of silently no-op-ing on a send.
      FCM_SERVICE_ACCOUNT_SSM_NAME              = ""
      COGNITO_USER_POOL_ID                      = aws_cognito_user_pool.users.id
      COGNITO_APP_CLIENT_ID                     = aws_cognito_user_pool_client.web.id
      COGNITO_APP_CLIENT_IDS                    = join(",", [aws_cognito_user_pool_client.web.id, aws_cognito_user_pool_client.android.id])
      ABUSE_BURST_GUARD_ENABLED                 = tostring(var.abuse_burst_guard_enabled)
      ABUSE_GLOBAL_REQUESTS_PER_MINUTE          = tostring(var.abuse_global_requests_per_minute)
      ABUSE_AI_REQUESTS_PER_MINUTE              = tostring(var.abuse_ai_requests_per_minute)
      ABUSE_ANALYTICS_BATCHES_PER_MINUTE        = tostring(var.abuse_analytics_batches_per_minute)
      ABUSE_AUTH_WRITE_REQUESTS_PER_MINUTE      = tostring(var.abuse_auth_write_requests_per_minute)
      ABUSE_DUEL_WRITE_REQUESTS_PER_MINUTE      = tostring(var.abuse_duel_write_requests_per_minute)
      ABUSE_PUBLIC_READ_REQUESTS_PER_MINUTE     = tostring(var.abuse_public_read_requests_per_minute)
      ABUSE_PARTY_ROOM_POLL_REQUESTS_PER_MINUTE = tostring(var.abuse_party_room_poll_requests_per_minute)
      OPS_ALERTS_TOPIC_ARN                      = aws_sns_topic.ops_alerts.arn
      OPS_ERROR_NOTIFICATIONS_ENABLED           = tostring(var.ops_error_notifications_enabled)
      OPS_ERROR_NOTIFICATION_COOLDOWN_SECONDS   = tostring(var.ops_error_notification_cooldown_seconds)
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.lambda_basic_execution,
    aws_cloudwatch_log_group.lambda_logs
  ]

  tags = {
    Name        = "Moral Torture Machine API"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

# TASK-64: DynamoDB TTL cannot delete a Cognito identity or cascade through
# shared Duel/Party rows. Run the same idempotent deletion logic once per day
# for accounts and profiles that have been inactive for twelve months.
resource "aws_cloudwatch_log_group" "retention_sweep_logs" {
  name              = "/aws/lambda/${var.stack_name}-retention-sweep"
  retention_in_days = var.log_retention_days

  tags = {
    Name        = "Moral Torture Machine Retention Sweep Logs"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

resource "aws_lambda_function" "retention_sweep" {
  function_name    = "${var.stack_name}-retention-sweep"
  filename         = "${path.module}/../lambda_function.zip"
  source_code_hash = filebase64sha256("${path.module}/../lambda_function.zip")
  handler          = "backend_fastapi.retention_sweep_handler"
  runtime          = "python3.11"
  role             = aws_iam_role.retention_sweep_role.arn
  timeout          = 30
  memory_size      = 512

  environment {
    variables = {
      DYNAMODB_TABLE                          = aws_dynamodb_table.dilemmas.name
      ANALYTICS_TABLE                         = aws_dynamodb_table.user_analytics.name
      PRODUCT_EVENTS_TABLE                    = aws_dynamodb_table.product_events.name
      USERS_TABLE                             = aws_dynamodb_table.users.name
      MORAL_PROFILES_TABLE                    = aws_dynamodb_table.moral_profiles.name
      CHALLENGES_TABLE                        = aws_dynamodb_table.challenges.name
      CHALLENGE_PARTICIPANTS_TABLE            = aws_dynamodb_table.challenge_participants.name
      PARTY_ROOMS_TABLE                       = aws_dynamodb_table.party_rooms.name
      PARTY_PARTICIPANTS_TABLE                = aws_dynamodb_table.party_participants.name
      DAILY_MORAL_CRIME_VOTES_TABLE           = aws_dynamodb_table.daily_moral_crime_votes.name
      OPS_ERROR_ALERTS_TABLE                  = aws_dynamodb_table.ops_error_alerts.name
      PUSH_SUBSCRIPTIONS_TABLE                = aws_dynamodb_table.push_subscriptions.name
      GROQ_API_KEY_SSM_NAME                   = aws_ssm_parameter.groq_api_key.name
      ANALYTICS_FINGERPRINT_SECRET_SSM_NAME   = aws_ssm_parameter.analytics_fingerprint_pepper.name
      VAPID_PRIVATE_KEY_SSM_NAME              = aws_ssm_parameter.vapid_private_key.name
      VAPID_SUBJECT                           = "mailto:tommasobersani@gmail.com"
      FCM_SERVICE_ACCOUNT_SSM_NAME            = ""
      COGNITO_USER_POOL_ID                    = aws_cognito_user_pool.users.id
      COGNITO_APP_CLIENT_ID                   = aws_cognito_user_pool_client.web.id
      COGNITO_APP_CLIENT_IDS                  = join(",", [aws_cognito_user_pool_client.web.id, aws_cognito_user_pool_client.android.id])
      OPS_ALERTS_TOPIC_ARN                    = aws_sns_topic.ops_alerts.arn
      OPS_ERROR_NOTIFICATIONS_ENABLED         = tostring(var.ops_error_notifications_enabled)
      OPS_ERROR_NOTIFICATION_COOLDOWN_SECONDS = tostring(var.ops_error_notification_cooldown_seconds)
    }
  }

  depends_on = [
    aws_iam_role_policy.retention_sweep_permissions,
    aws_cloudwatch_log_group.retention_sweep_logs,
  ]

  tags = {
    Name        = "Moral Torture Machine Retention Sweep"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

resource "aws_cloudwatch_event_rule" "retention_sweep" {
  name                = "${var.stack_name}-retention-sweep"
  description         = "Delete expired account/profile data once per day"
  schedule_expression = "rate(1 day)"
}

resource "aws_cloudwatch_event_target" "retention_sweep" {
  rule      = aws_cloudwatch_event_rule.retention_sweep.name
  target_id = "retention-sweep"
  arn       = aws_lambda_function.retention_sweep.arn
}

resource "aws_lambda_permission" "retention_sweep" {
  statement_id  = "allow-retention-sweep"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.retention_sweep.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.retention_sweep.arn
}

# TASK-376: hourly Daily Moral Crime push. Its own function and role so a
# timer-triggered job can only touch what sending a push needs: the
# subscription table (read, mark the window as sent, prune dead devices), the
# Daily votes (read yesterday's vote), the two analytics tables event tracking
# writes to, and the VAPID key. Free Tier verified 2026-10-25 against the
# official pricing pages: EventBridge Scheduler includes 14,000,000
# invocations per month at no charge (this uses about 720), and Lambda
# includes 1,000,000 requests and 400,000 GB-seconds per month.
resource "aws_iam_role" "push_digest_role" {
  name                 = "${var.stack_name}-push-digest-role"
  permissions_boundary = aws_iam_policy.workload_boundary.arn

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })

  tags = {
    Name        = "Moral Torture Machine Push Digest Role"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

resource "aws_cloudwatch_log_group" "push_digest_logs" {
  name              = "/aws/lambda/${var.stack_name}-push-digest"
  retention_in_days = var.log_retention_days

  tags = {
    Name        = "Moral Torture Machine Push Digest Logs"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_role_policy" "push_digest_permissions" {
  name = "push-digest-send"
  role = aws_iam_role.push_digest_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "dynamodb:Scan",
          "dynamodb:Query",
          "dynamodb:GetItem",
          "dynamodb:UpdateItem",
          "dynamodb:DeleteItem"
        ]
        Resource = [aws_dynamodb_table.push_subscriptions.arn]
      },
      {
        Effect   = "Allow"
        Action   = ["dynamodb:GetItem"]
        Resource = [aws_dynamodb_table.daily_moral_crime_votes.arn]
      },
      {
        # Delivery events (push_delivery_succeeded/failed) are tracked like
        # any other server-side event: a raw row plus its daily aggregate.
        Effect   = "Allow"
        Action   = ["dynamodb:PutItem"]
        Resource = [aws_dynamodb_table.user_analytics.arn]
      },
      {
        Effect   = "Allow"
        Action   = ["dynamodb:UpdateItem"]
        Resource = [aws_dynamodb_table.analytics_daily_aggregates.arn]
      },
      {
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = [aws_ssm_parameter.vapid_private_key.arn]
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = ["${aws_cloudwatch_log_group.push_digest_logs.arn}:*"]
      }
    ]
  })
}

resource "aws_lambda_function" "push_digest" {
  function_name    = "${var.stack_name}-push-digest"
  filename         = "${path.module}/../lambda_function.zip"
  source_code_hash = filebase64sha256("${path.module}/../lambda_function.zip")
  handler          = "backend_fastapi.push_digest_handler"
  runtime          = "python3.11"
  role             = aws_iam_role.push_digest_role.arn
  timeout          = 120
  memory_size      = 256

  environment {
    variables = {
      ANALYTICS_TABLE                  = aws_dynamodb_table.user_analytics.name
      ANALYTICS_DAILY_AGGREGATES_TABLE = aws_dynamodb_table.analytics_daily_aggregates.name
      DAILY_MORAL_CRIME_VOTES_TABLE    = aws_dynamodb_table.daily_moral_crime_votes.name
      PUSH_SUBSCRIPTIONS_TABLE         = aws_dynamodb_table.push_subscriptions.name
      VAPID_PRIVATE_KEY_SSM_NAME       = aws_ssm_parameter.vapid_private_key.name
      VAPID_SUBJECT                    = "mailto:tommasobersani@gmail.com"
      FCM_SERVICE_ACCOUNT_SSM_NAME     = ""
    }
  }

  depends_on = [
    aws_iam_role_policy.push_digest_permissions,
    aws_cloudwatch_log_group.push_digest_logs,
  ]

  tags = {
    Name        = "Moral Torture Machine Push Digest"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_role" "push_digest_scheduler_role" {
  name                 = "${var.stack_name}-push-digest-scheduler-role"
  permissions_boundary = aws_iam_policy.workload_boundary.arn

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "scheduler.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })

  tags = {
    Name        = "Moral Torture Machine Push Digest Scheduler Role"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

resource "aws_iam_role_policy" "push_digest_scheduler_permissions" {
  name = "invoke-push-digest"
  role = aws_iam_role.push_digest_scheduler_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["lambda:InvokeFunction"]
      Resource = [aws_lambda_function.push_digest.arn]
    }]
  })
}

# Hourly, not daily: each device is notified at the first run after the Daily
# window opens (09:00 UTC) in which it is daytime locally. The handler marks
# the window as sent before sending, so an overlapping or repeated run cannot
# notify anyone twice.
resource "aws_scheduler_schedule" "push_digest" {
  name        = "${var.stack_name}-push-digest"
  description = "Hourly Daily Moral Crime push: yesterday's verdict and today's case"

  schedule_expression = "rate(1 hour)"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.push_digest.arn
    role_arn = aws_iam_role.push_digest_scheduler_role.arn
  }

  depends_on = [aws_iam_role_policy.push_digest_scheduler_permissions]
}

# API Gateway HTTP API
resource "aws_apigatewayv2_api" "api" {
  name          = "${var.stack_name}-api"
  protocol_type = "HTTP"

  cors_configuration {
    allow_credentials = true
    allow_headers     = ["*"]
    allow_methods     = ["*"]
    allow_origins     = var.cors_allowed_origins
    max_age           = 0
  }

  tags = {
    Name        = "Moral Torture Machine API Gateway"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

# CloudWatch Log Group for API Gateway
resource "aws_cloudwatch_log_group" "api_logs" {
  name              = "/aws/apigateway/${aws_apigatewayv2_api.api.name}"
  retention_in_days = var.log_retention_days

  tags = {
    Name        = "Moral Torture Machine API Gateway Logs"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

# API Gateway Stage
resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.api.id
  name        = "$default"
  auto_deploy = true

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api_logs.arn
    format = jsonencode({
      httpMethod     = "$context.httpMethod"
      protocol       = "$context.protocol"
      requestId      = "$context.requestId"
      requestTime    = "$context.requestTime"
      responseLength = "$context.responseLength"
      routeKey       = "$context.routeKey"
      status         = "$context.status"
    })
  }

  tags = {
    Name        = "Moral Torture Machine API Stage"
    Environment = var.environment
    ManagedBy   = "Terraform"
  }
}

# API Gateway Lambda Integration
resource "aws_apigatewayv2_integration" "lambda" {
  api_id                 = aws_apigatewayv2_api.api.id
  integration_type       = "AWS_PROXY"
  integration_method     = "POST"
  integration_uri        = aws_lambda_function.api.invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 30000
}

# API Gateway Catch-all Route
resource "aws_apigatewayv2_route" "default" {
  api_id    = aws_apigatewayv2_api.api.id
  route_key = "$default"
  target    = "integrations/${aws_apigatewayv2_integration.lambda.id}"
}

# Lambda Permission for API Gateway
resource "aws_lambda_permission" "api_gateway" {
  statement_id  = "allow-api-gateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.api.execution_arn}/*/*"
}

# Null resource to populate DynamoDB with dilemmas
resource "null_resource" "populate_dynamodb" {
  count = var.populate_db ? 1 : 0

  triggers = {
    dilemmas_data = filemd5("${path.module}/../data/dilemmas_it.json")
    table_name    = aws_dynamodb_table.dilemmas.name
  }

  provisioner "local-exec" {
    command = <<-EOT
      cd ${path.module}/..
      python3 -m pip install -q boto3
      python3 scripts/populate_dynamodb_multilang.py ${aws_dynamodb_table.dilemmas.name}
    EOT
  }

  depends_on = [aws_dynamodb_table.dilemmas]
}
