import hashlib
import hmac
import html
import json
import logging
import os
import random
import re
import secrets
import time
from collections import Counter, defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from math import ceil
from pathlib import Path
from threading import Lock
from typing import Any
from urllib.parse import urlparse

import boto3
import http_ece
import jwt
import requests
from boto3.dynamodb.conditions import Key
from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from jwt import InvalidTokenError, PyJWKClient
from mangum import Mangum
from py_vapid import Vapid02 as Vapid
from py_vapid.utils import b64urldecode, b64urlencode
from pydantic import BaseModel, Field, field_validator

# archetype_engine.py is deployed as a flat sibling of this file (see
# .github/workflows/deploy.yml), so the same import must resolve whether this
# module is loaded as a bare top-level module (Lambda), as `src.backend_fastapi`
# (local uvicorn), or as `backend.src.backend_fastapi` (unit tests).
try:
    from src.archetype_engine import assign_archetype, compute_dimension_averages
    from src.compatibility_engine import compute_compatibility
    from src.party_awards import compute_party_room_awards
except ImportError:
    try:
        from .archetype_engine import assign_archetype, compute_dimension_averages
        from .compatibility_engine import compute_compatibility
        from .party_awards import compute_party_room_awards
    except ImportError:
        from archetype_engine import assign_archetype, compute_dimension_averages
        from compatibility_engine import compute_compatibility
        from party_awards import compute_party_room_awards

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Initialize FastAPI app
app = FastAPI(title="Moral Torture Machine API")

CORS_ALLOWED_ORIGINS = [
    "https://moraltorturemachine.com",
    "https://www.moraltorturemachine.com",
    "https://tommaiberone.github.io",
    "https://d1vklv6uo7wyz2.cloudfront.net",  # legacy
    "https://d2l4ckgwzkl5t3.cloudfront.net",
    "http://localhost:3000",
    "http://localhost:5173",
    "https://localhost",  # Capacitor Android/iOS app
    "capacitor://localhost",  # Capacitor fallback
]

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=[
        "Content-Type",
        "Accept",
        "X-Session-Id",
        "X-Anonymous-User-Id",
        "X-Install-Id",
        "X-Client-Platform",
        "X-App-Version",
        "X-Client-Language",
        "X-Time-Zone",
        "Authorization",
    ],
    expose_headers=["Content-Type"],
)

# Environment variables
DYNAMODB_TABLE = os.getenv("DYNAMODB_TABLE", "moral-torture-machine-dilemmas")
ANALYTICS_TABLE = os.getenv("ANALYTICS_TABLE", "moral-torture-machine-user-analytics")
PRODUCT_EVENTS_TABLE = os.getenv("PRODUCT_EVENTS_TABLE", "prod-moral-torture-machine-product-events")
# TASK-300.1/ADR-137: write-time aggregate counters for the admin analytics
# dashboard's purely-additive metrics, so it stops needing a full Scan of the
# two tables above for those fields.
ANALYTICS_DAILY_AGGREGATES_TABLE = os.getenv(
    "ANALYTICS_DAILY_AGGREGATES_TABLE",
    "prod-moral-torture-machine-analytics-daily-aggregates",
)
USERS_TABLE = os.getenv("USERS_TABLE", "moral-torture-machine-users")
MORAL_PROFILES_TABLE = os.getenv("MORAL_PROFILES_TABLE", "moral-torture-machine-moral-profiles")
CHALLENGES_TABLE = os.getenv("CHALLENGES_TABLE", "moral-torture-machine-challenges")
CHALLENGE_PARTICIPANTS_TABLE = os.getenv("CHALLENGE_PARTICIPANTS_TABLE", "moral-torture-machine-challenge-participants")
PARTY_ROOMS_TABLE = os.getenv("PARTY_ROOMS_TABLE", "moral-torture-machine-party-rooms")
PARTY_PARTICIPANTS_TABLE = os.getenv("PARTY_PARTICIPANTS_TABLE", "moral-torture-machine-party-participants")
DAILY_MORAL_CRIME_VOTES_TABLE = os.getenv(
    "DAILY_MORAL_CRIME_VOTES_TABLE",
    "moral-torture-machine-daily-moral-crime-votes",
)
OPS_ERROR_ALERTS_TABLE = os.getenv("OPS_ERROR_ALERTS_TABLE", "moral-torture-machine-ops-error-alerts")
PUSH_SUBSCRIPTIONS_TABLE = os.getenv("PUSH_SUBSCRIPTIONS_TABLE", "moral-torture-machine-push-subscriptions")
GAMEBOOK_WAITLIST_TABLE = os.getenv("GAMEBOOK_WAITLIST_TABLE", "moral-torture-machine-gamebook-waitlist")
# TASK-30/113: same bucket the frontend deploy already syncs to (frontend/terraform),
# just a dedicated prefix within it for bot-only pre-rendered profile previews.
FRONTEND_BUCKET_NAME = os.getenv("FRONTEND_BUCKET_NAME", "prod-moral-torture-machine-frontend")
AWS_REGION = os.getenv("AWS_REGION", "eu-west-1")
GROQ_API_KEY_SSM_NAME = os.getenv("GROQ_API_KEY_SSM_NAME", "")
ANALYTICS_FINGERPRINT_SECRET_SSM_NAME = os.getenv(
    "ANALYTICS_FINGERPRINT_SECRET_SSM_NAME",
    "",
)
# TASK-274: web_push channel. The private key is a raw base64url P-256 scalar
# (py_vapid.Vapid.from_string), not a PEM - see the task's implementation
# notes for how to generate one.
VAPID_PRIVATE_KEY_SSM_NAME = os.getenv("VAPID_PRIVATE_KEY_SSM_NAME", "")
VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "mailto:tommasobersani@gmail.com")
# TASK-274: fcm channel. Not yet provisioned - no Firebase project exists in
# this stack. Left empty until TASK-45 creates one and sets this; until then
# get_fcm_service_account() raises a clear 503 instead of silently no-op-ing.
FCM_SERVICE_ACCOUNT_SSM_NAME = os.getenv("FCM_SERVICE_ACCOUNT_SSM_NAME", "")
COGNITO_USER_POOL_ID = os.getenv("COGNITO_USER_POOL_ID", "")
COGNITO_APP_CLIENT_ID = os.getenv("COGNITO_APP_CLIENT_ID", "")
COGNITO_APP_CLIENT_IDS = tuple(
    client_id.strip()
    for client_id in os.getenv("COGNITO_APP_CLIENT_IDS", COGNITO_APP_CLIENT_ID).split(",")
    if client_id.strip()
)


def _env_positive_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
        return value if value > 0 else default
    except ValueError:
        return default


ABUSE_BURST_GUARD_ENABLED = os.getenv("ABUSE_BURST_GUARD_ENABLED", "true").lower() == "true"
ABUSE_GLOBAL_REQUESTS_PER_MINUTE = _env_positive_int("ABUSE_GLOBAL_REQUESTS_PER_MINUTE", 120)
ABUSE_AI_REQUESTS_PER_MINUTE = _env_positive_int("ABUSE_AI_REQUESTS_PER_MINUTE", 12)
ABUSE_ANALYTICS_BATCHES_PER_MINUTE = _env_positive_int(
    "ABUSE_ANALYTICS_BATCHES_PER_MINUTE",
    30,
)
ABUSE_AUTH_WRITE_REQUESTS_PER_MINUTE = _env_positive_int(
    "ABUSE_AUTH_WRITE_REQUESTS_PER_MINUTE",
    10,
)
ABUSE_DUEL_WRITE_REQUESTS_PER_MINUTE = _env_positive_int(
    "ABUSE_DUEL_WRITE_REQUESTS_PER_MINUTE",
    15,
)
# TASK-67: public, unauthenticated reads (profiles, challenge teasers/compare,
# batch dilemma lookup) had no bucket of their own beyond the "global" one,
# even though they are the endpoints someone probing non-enumerable tokens
# would hit hardest. Separate and slightly tighter than "global" so scraping
# these specifically is throttled without touching unrelated traffic.
ABUSE_PUBLIC_READ_REQUESTS_PER_MINUTE = _env_positive_int(
    "ABUSE_PUBLIC_READ_REQUESTS_PER_MINUTE",
    60,
)
# TASK-46/47: Party Room is polled by every participant every 1-2s while a
# room is active (ADR-050), so it needs a much higher ceiling per source than
# the occasional "public_read" checks elsewhere - 60/min would be exhausted
# by a single actively-polling participant alone.
ABUSE_PARTY_ROOM_POLL_REQUESTS_PER_MINUTE = _env_positive_int(
    "ABUSE_PARTY_ROOM_POLL_REQUESTS_PER_MINUTE",
    90,
)
# TASK-246: /health previously fell through to the generic "global" bucket
# (120/min per source) despite doing five DynamoDB DescribeTable calls plus
# one SSM GetParameter per hit - a real, unauthenticated liveness probe
# never needs anywhere near that rate (an uptime monitor typically pings
# every 30-60s), so a much tighter dedicated bucket limits how much AWS API
# call volume a single source can generate through it.
ABUSE_HEALTH_CHECK_REQUESTS_PER_MINUTE = _env_positive_int(
    "ABUSE_HEALTH_CHECK_REQUESTS_PER_MINUTE",
    20,
)

# TASK-104: email every 4xx/5xx via the existing ops_alerts SNS topic
# (ADR-031). Coalesced per (status_code, path) rather than per request, so a
# burst of the same ordinary client error (e.g. a repeated 409/404 during
# normal Duel usage) does not flood the owner's inbox; each distinct
# (status_code, path) signature can notify at most once per cooldown window.
OPS_ALERTS_TOPIC_ARN = os.getenv("OPS_ALERTS_TOPIC_ARN", "")
OPS_ERROR_NOTIFICATIONS_ENABLED = os.getenv("OPS_ERROR_NOTIFICATIONS_ENABLED", "true").lower() == "true"
OPS_ERROR_NOTIFICATION_COOLDOWN_SECONDS = _env_positive_int(
    "OPS_ERROR_NOTIFICATION_COOLDOWN_SECONDS",
    600,
)
# TASK-129: how long a persisted ops error alert row survives before TTL
# cleanup - a recent-history audit trail for triage (see the
# ops-alerts-sweep skill), not permanent storage.
OPS_ERROR_ALERT_TTL_SECONDS = 30 * 24 * 60 * 60

# TASK-34: abandoned challenges (never joined/completed) expire via TTL.
CHALLENGE_TTL_SECONDS = 30 * 24 * 60 * 60

# Raw first-party analytics (legacy per-session table and product events)
# retain for 90 days, per doc-1's retention policy.
ANALYTICS_RAW_RETENTION_SECONDS = 90 * 24 * 60 * 60

# Daily Moral Crime stores a private, anonymous-first participation row and a
# separate aggregate row for each global day. Both expire with the same
# 90-day window as first-party analytics, while already-derived public
# aggregates are never linked to an account identity.
DAILY_MORAL_CRIME_RETENTION_SECONDS = 90 * 24 * 60 * 60
DAILY_MORAL_CRIME_RELEASE_HOUR_UTC = 9
DAILY_MORAL_CRIME_AGGREGATE_KEY = "aggregate"
DAILY_MORAL_CRIME_PARTICIPANT_PREFIX = "participant#"
DAILY_MORAL_CRIME_ANALYTICS_STAGES = (
    ("viewed", "daily_moral_crime_viewed"),
    ("voted", "daily_moral_crime_vote_cast"),
    ("revealed", "daily_moral_crime_revealed"),
    ("shared", "daily_moral_crime_audience_shared"),
)

# TASK-215: per-participant stages only (host-only actions like
# create/start/advance/rematch are counted separately in
# PARTY_ROOM_HOST_ACTION_EVENTS below) so the funnel reflects "how far did a
# person get", not "who happened to be the host". party_room_entered fires
# for the host and every joiner alike once they are in the room.
# party_invite_sent (TASK-400) sits with the separate counts too: anyone in the
# lobby can send it, but most people never need to, so it is not a stage.
PARTY_ROOM_ANALYTICS_STAGES = (
    ("entered", "party_room_entered"),
    ("voted", "party_room_vote_submitted"),
    ("shared", "party_room_recap_shared"),
)
PARTY_ROOM_HOST_ACTION_EVENTS = (
    ("createClicked", "party_room_create_clicked"),
    ("started", "party_room_started_ui"),
    ("advanced", "party_room_advanced_ui"),
    ("rematchCreated", "party_room_rematch_created"),
    ("inviteSent", "party_invite_sent"),
)

# TASK-215: the Duel loop inherently spans two people (creator, invitee), so
# unlike the other funnels this one intentionally counts distinct identities
# across both sides of the invite rather than one person's own journey -
# stage order still tracks how far the *pair* got, from a challenge existing
# to being compared.
MORAL_DUEL_ANALYTICS_STAGES = (
    ("challengeCreated", "challenge_share_ready"),
    ("landingViewed", "challenge_landing_viewed"),
    ("joined", "challenge_joined_client"),
    ("completed", "challenge_completed_client"),
    ("compared", "challenge_compare_viewed"),
)

# TASK-275: Web Push funnel, followed per identity from prompt to open. The
# stages are all events about the *same* person - the Duel creator - because
# send_push_notification attributes delivery to the recipient (see
# _track_duel_event). Subscriptions made from the account page skip the
# prompt, so "subscribed" can exceed "promptShown"; that is expected.
PUSH_ANALYTICS_STAGES = (
    ("promptShown", "push_prompt_shown"),
    ("subscribed", "push_subscribed"),
    ("delivered", "push_delivery_succeeded"),
    ("opened", "push_notification_opened"),
)
PUSH_ACTION_EVENTS = (
    ("dismissed", "push_prompt_dismissed"),
    ("permissionDenied", "push_permission_denied"),
    ("unsubscribed", "push_unsubscribed"),
    ("deliveryFailed", "push_delivery_failed"),
    ("autoSilenced", "push_topic_auto_silenced"),
)
# Events the server writes on someone's behalf (a push it sent them). They
# carry the recipient's identity so the push funnel can follow one person, but
# they are not the person doing anything, so they must never count as that
# person being active - otherwise every push would make D1/D7 retention look
# better by itself.
PUSH_SERVER_EVENTS = frozenset({
    "push_delivery_succeeded",
    "push_delivery_failed",
    "push_topic_auto_silenced",
})

# The generic solo-test funnel (test_started -> ... -> shared): each stage
# accepts either of two event names because the legacy and product event
# generations named the same milestone differently. Module-level (TASK-300.2/
# ADR-137) so both build_analytics_overview's Scan-derived computation and
# _set_aggregate_increments' write-time Set contributions share one
# definition instead of risking two independently-maintained copies drifting
# apart.
GENERIC_FUNNEL_STAGES = (
    ("test_started", frozenset({"test_started", "dilemma_fetched"})),
    ("answered", frozenset({"answer_selected", "vote_cast"})),
    ("test_completed", frozenset({"test_completed", "results_analyzed"})),
    ("result_viewed", frozenset({"result_viewed", "results_analyzed"})),
    ("shared", frozenset({"share_clicked"})),
)

# TASK-64: accounts and shareable profiles expire after twelve months without
# activity. Shorter domain-specific limits (analytics, challenges, Party Room,
# and operational alerts) remain defined separately below/above.
ACCOUNT_RETENTION_SECONDS = 365 * 24 * 60 * 60
PROFILE_RETENTION_SECONDS = 365 * 24 * 60 * 60
# Refreshing an activity timestamp at most once a day is sufficient for a
# twelve-month lifecycle while avoiding one DynamoDB write per authenticated
# request/poll.
ACTIVITY_REFRESH_INTERVAL_SECONDS = 24 * 60 * 60

# TASK-46/47: Party Room (ADR-050 - HTTP polling, not WebSocket). Rooms are a
# short-lived, same-session activity, so a much shorter TTL than Duel
# challenges is appropriate. The room code is short/typeable (for QR fallback
# and verbal sharing) rather than a long opaque token like Duel's; that's
# safe because a room carries no private data and expires quickly.
PARTY_ROOM_TTL_SECONDS = 6 * 60 * 60
# TASK-199: how long a "participant_left" tombstone survives after account
# deletion cascades through an in-progress room. Only long enough for any
# still-open tab polling every POLL_INTERVAL_MS to see the distinct status at
# least once - not a real TTL extension, just enough slack to not race a
# client's next poll.
PARTY_ROOM_TOMBSTONE_TTL_SECONDS = 15 * 60
PARTY_ROOM_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O/1/I/L
PARTY_ROOM_CODE_LENGTH = 6
PARTY_ROOM_MIN_DILEMMAS = 3
PARTY_ROOM_MAX_DILEMMAS = 12
PARTY_ROOM_DEFAULT_DILEMMAS = 5  # TASK-203: standardized to match Solo Evaluation
PARTY_ROOM_MAX_PARTICIPANTS = 20
PARTY_ROOM_MIN_PARTICIPANTS_TO_START = 2
# TASK-123, at the user's explicit request: this is a game meant for
# discussion, not a race against a clock. Voting has no time limit (a round
# only ends once everyone has voted) and the reveal only ends when the host
# explicitly advances - see _advance_party_room_if_due. This is a pure
# abandoned-room safety net, never a visible countdown.
PARTY_ROOM_SAFETY_TIMEOUT_MS = 10 * 60 * 1000
# TASK-270 follow-up: best-effort read-through cache for the polled GET only
# (backend_fastapi.py's get_party_room / _get_room_cached), scoped to this
# warm Lambda container's lifetime - same "one execution environment, no
# shared state" pattern as enforce_zero_cost_burst_guard's rate limiter.
# Several participants in the same room often poll close together; within
# this window a request that lands on the same warm container reuses the
# last GetItem instead of repeating it. Never used by join/start/advance/
# vote, which always read the real current state directly - a stale read
# there would just cost a spurious 409 on the ConditionExpression, not a
# correctness bug, but there is no reason to accept even that on paths that
# fire once per round instead of once per poll.
PARTY_ROOM_READ_CACHE_TTL_SECONDS = 0.6

# Model fallback strategy - ordered by capability, highest first. Refreshed
# 2026-08-05 (TASK-162) against GroqCloud's Supported Models page: models no
# longer listed there (qwen/qwen3-32b, both llama-4 variants, both
# moonshotai/kimi-k2 variants, llama-guard-4-12b, allam-2-7b) were dropped
# rather than left to silently fail; qwen/qwen3.6-27b is new. Rate limits
# below are the Developer plan TPM/RPM shown on that page (it no longer
# publishes TPD). The two prompt-guard classifier models (not general chat
# models) were dropped at the user's explicit request (TASK-163) - they were
# unlikely to ever produce a usable completion for this app's prompts.
# Refreshed again 2026-10-06 against GET /openai/v1/models with the prod key:
# llama-3.3-70b-versatile, llama-3.1-8b-instant, qwen/qwen3.6-27b and both
# groq/compound variants now return 404, so every call was paying for failed
# hops before reaching gpt-oss-120b. qwen/qwen3.6-27b is replaced by
# qwen/qwen3.8-27b, which returns plain content with no <think> block.
MODEL_FALLBACK_CHAIN = [
    "openai/gpt-oss-120b",                 # High capability
    "qwen/qwen3.8-27b",                    # High capability
    "openai/gpt-oss-20b",                  # Medium capability
]

# Initialize AWS clients
s3_client = boto3.client('s3', region_name=AWS_REGION)
dynamodb = boto3.resource('dynamodb', region_name=AWS_REGION)
# TASK-213: a plain low-level client, deliberately NOT dynamodb.meta.client.
# boto3's DynamoDB resource attaches an auto-serialization event handler to
# its underlying client that transforms native Python values into the
# low-level AttributeValue wire format - but that handler fires for every
# call made through the shared client, including .meta.client. Any caller
# that builds already-serialized AttributeValue dicts by hand (as
# _dynamodb_item() does for transact_write_items) and sends them through
# dynamodb.meta.client gets them serialized a *second* time, turning e.g.
# {"N": "1"} into {"M": {"N": {"S": "1"}}} - DynamoDB then rejects it with
# "Incorrect operand type for operator or function; operator: ADD, operand
# type: MAP". A client created directly via boto3.client(), never touched by
# a resource, has no such handler and sends the already-serialized shape
# unchanged. Confirmed by reproducing both outcomes against the live table
# with an otherwise byte-identical payload.
dynamodb_client = boto3.client('dynamodb', region_name=AWS_REGION)
table = dynamodb.Table(DYNAMODB_TABLE)
analytics_table = dynamodb.Table(ANALYTICS_TABLE)
product_events_table = dynamodb.Table(PRODUCT_EVENTS_TABLE)
analytics_daily_aggregates_table = dynamodb.Table(ANALYTICS_DAILY_AGGREGATES_TABLE)
users_table = dynamodb.Table(USERS_TABLE)
moral_profiles_table = dynamodb.Table(MORAL_PROFILES_TABLE)
challenges_table = dynamodb.Table(CHALLENGES_TABLE)
challenge_participants_table = dynamodb.Table(CHALLENGE_PARTICIPANTS_TABLE)
party_rooms_table = dynamodb.Table(PARTY_ROOMS_TABLE)
party_participants_table = dynamodb.Table(PARTY_PARTICIPANTS_TABLE)
daily_moral_crime_votes_table = dynamodb.Table(DAILY_MORAL_CRIME_VOTES_TABLE)
ops_error_alerts_table = dynamodb.Table(OPS_ERROR_ALERTS_TABLE)
push_subscriptions_table = dynamodb.Table(PUSH_SUBSCRIPTIONS_TABLE)
gamebook_waitlist_table = dynamodb.Table(GAMEBOOK_WAITLIST_TABLE)
ssm_client = boto3.client('ssm', region_name=AWS_REGION)
sns_client = boto3.client('sns', region_name=AWS_REGION)
cognito_idp_client = boto3.client('cognito-idp', region_name=AWS_REGION)

# Cache for API key (retrieved once at cold start)
_api_key_cache = None
_analytics_fingerprint_secret_cache = None
_vapid_private_key_cache = None
_fcm_service_account_cache: dict[str, Any] | None = None
_fcm_access_token_cache: dict[str, Any] = {"token": None, "expiresAt": 0}
_analytics_overview_cache = {}
_cognito_jwks_client = None
_burst_windows = defaultdict(deque)
_burst_lock = Lock()
_burst_request_count = 0
_ops_notification_last_sent: dict[str, float] = {}
_ops_notification_lock = Lock()
_daily_moral_crime_catalog_cache: dict[str, Any] | None = None
_gamebook_chapters_cache: dict[str, dict[str, Any]] | None = None
_dynamodb_type_serializer = TypeSerializer()

def get_groq_api_key() -> str:
    """Retrieve Groq API key from AWS SSM Parameter Store with caching"""
    global _api_key_cache

    if _api_key_cache is not None:
        return _api_key_cache

    # Fallback to environment variable for local development
    local_api_key = os.getenv("API_KEY")
    if local_api_key:
        logger.info("Using API key from environment variable (local development)")
        _api_key_cache = local_api_key
        return _api_key_cache

    if not GROQ_API_KEY_SSM_NAME:
        raise ValueError("GROQ_API_KEY_SSM_NAME not configured")

    try:
        logger.info(f"Retrieving API key from SSM Parameter Store: {GROQ_API_KEY_SSM_NAME}")
        response = ssm_client.get_parameter(Name=GROQ_API_KEY_SSM_NAME, WithDecryption=True)
        _api_key_cache = response['Parameter']['Value']
        logger.info("Successfully retrieved API key from SSM Parameter Store")
        return _api_key_cache
    except Exception as e:
        logger.error(f"Failed to retrieve API key from SSM Parameter Store: {e!s}")
        raise HTTPException(
            status_code=500,
            detail="API key configuration error"
        )

def get_analytics_fingerprint_secret() -> str:
    """Load the private pepper used only for analytics network pseudonyms."""
    global _analytics_fingerprint_secret_cache

    if _analytics_fingerprint_secret_cache is not None:
        return _analytics_fingerprint_secret_cache

    local_secret = os.getenv("ANALYTICS_FINGERPRINT_SECRET")
    if local_secret and local_secret != "SET_THIS_LATER":
        _analytics_fingerprint_secret_cache = local_secret
        return _analytics_fingerprint_secret_cache

    if not ANALYTICS_FINGERPRINT_SECRET_SSM_NAME:
        raise HTTPException(status_code=503, detail="Analytics fingerprinting is not configured")

    try:
        response = ssm_client.get_parameter(
            Name=ANALYTICS_FINGERPRINT_SECRET_SSM_NAME,
            WithDecryption=True,
        )
        secret = response["Parameter"]["Value"]
        if not secret or secret == "SET_THIS_LATER":
            raise ValueError("Analytics fingerprint secret has not been initialized")
        _analytics_fingerprint_secret_cache = secret
        return _analytics_fingerprint_secret_cache
    except HTTPException:
        raise
    except Exception as error:
        logger.error("Failed to retrieve analytics fingerprint secret: %s", str(error))
        raise HTTPException(status_code=503, detail="Analytics fingerprinting is not configured")

def _extract_bearer_token(request: Request) -> str | None:
    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return token.strip()

def verify_cognito_id_token(token: str) -> dict[str, Any]:
    """Verify signature, issuer, audience, expiry, and token use."""
    global _cognito_jwks_client

    if not COGNITO_USER_POOL_ID or not COGNITO_APP_CLIENT_IDS:
        raise HTTPException(status_code=503, detail="Authentication is not configured")

    issuer = f"https://cognito-idp.{AWS_REGION}.amazonaws.com/{COGNITO_USER_POOL_ID}"
    if _cognito_jwks_client is None:
        _cognito_jwks_client = PyJWKClient(f"{issuer}/.well-known/jwks.json", cache_keys=True)

    try:
        signing_key = _cognito_jwks_client.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=list(COGNITO_APP_CLIENT_IDS),
            issuer=issuer,
            options={"require": ["exp", "iat", "sub"]},
        )
    except InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid or expired authentication token")
    except Exception as error:
        logger.warning("Unable to verify Cognito token: %s", type(error).__name__)
        raise HTTPException(status_code=401, detail="Unable to verify authentication token")

    if claims.get("token_use") != "id":
        raise HTTPException(status_code=401, detail="An ID token is required")
    return claims

def require_authenticated_user(request: Request) -> dict[str, Any]:
    token = _extract_bearer_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required")
    claims = verify_cognito_id_token(token)
    claims = require_active_cognito_user(claims)
    _touch_existing_account_activity(claims)
    return claims


def require_active_cognito_user(claims: dict[str, Any]) -> dict[str, Any]:
    """Reject a locally valid JWT once its Cognito identity was deleted.

    Signature verification alone deliberately has no network call, but a
    deleted/revoked user can otherwise keep an unexpired ID token for up to
    its normal lifetime. Authenticated routes must not recreate an account
    record during that interval after an account-deletion request.
    """
    if not COGNITO_USER_POOL_ID:
        # Local unit tests patch token verification without provisioning
        # Cognito. Production always sets the pool id through Terraform.
        return claims

    cognito_username = claims.get("cognito:username")
    if not isinstance(cognito_username, str) or not cognito_username:
        raise HTTPException(status_code=401, detail="Invalid authenticated user")

    try:
        cognito_idp_client.admin_get_user(
            UserPoolId=COGNITO_USER_POOL_ID,
            Username=cognito_username,
        )
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code")
        if code == "UserNotFoundException":
            raise HTTPException(status_code=401, detail="Account no longer exists")
        logger.warning("Unable to verify active Cognito user: %s", code or type(error).__name__)
        raise HTTPException(status_code=503, detail="Authentication service unavailable")
    return claims

def _claims_are_admin(claims: dict[str, Any]) -> bool:
    groups = claims.get("cognito:groups", [])
    if isinstance(groups, str):
        groups = [groups]
    return "admins" in groups

def require_analytics_admin(request: Request) -> None:
    """Authorize the analytics workspace exclusively through Cognito admins."""
    bearer_token = _extract_bearer_token(request)
    if not bearer_token:
        raise HTTPException(status_code=401, detail="Administrator authentication required")
    claims = require_active_cognito_user(verify_cognito_id_token(bearer_token))
    _touch_existing_account_activity(claims)
    if not _claims_are_admin(claims):
        raise HTTPException(status_code=403, detail="Administrator role required")

def get_optional_user(request: Request) -> dict[str, Any] | None:
    """Verify a bearer token if present; anonymous requests keep working with None."""
    token = _extract_bearer_token(request)
    if not token:
        return None
    try:
        claims = require_active_cognito_user(verify_cognito_id_token(token))
        _touch_existing_account_activity(claims)
        return claims
    except HTTPException:
        return None

def upsert_user_record(sub: str, claims: dict[str, Any]) -> None:
    """Idempotently persist a user record keyed by the immutable Cognito sub."""
    now = int(time.time() * 1000)
    expiration_time = int(time.time()) + ACCOUNT_RETENTION_SECONDS
    response = users_table.update_item(
        Key={"sub": sub},
        UpdateExpression=(
            "SET createdAt = if_not_exists(createdAt, :now), "
            "updatedAt = :now, "
            "lastActiveAt = :now, "
            "email = :email, "
            "cognitoUsername = :cognito_username, "
            "expirationTime = :expiration_time"
        ),
        ExpressionAttributeValues={
            ":now": now,
            ":email": claims.get("email"),
            ":cognito_username": claims.get("cognito:username"),
            ":expiration_time": expiration_time,
        },
        # TASK-300.5/ADR-137: UPDATED_OLD lets us tell a brand-new record
        # (no createdAt existed before this call) from a repeat call on an
        # already-known account, without a separate read - the only signal
        # _increment_registered_user_count needs to stay accurate without
        # ever double-counting a returning user.
        ReturnValues="UPDATED_OLD",
    )
    if "createdAt" not in response.get("Attributes", {}):
        _increment_registered_user_count()


def _touch_existing_account_activity(claims: dict[str, Any]) -> None:
    """Refresh a known app account's lifecycle without write amplification.

    The client heartbeats `/auth/me` after session restoration, while optional
    authenticated social routes also call this helper. The condition keeps the
    normal path to at most one retention write per account per day. New app
    records are created by the explicit auth/claim routes, not by an optional
    bearer token encountered on a public endpoint.
    """
    if not COGNITO_USER_POOL_ID:
        # Keep local unit tests and standalone local development free of a
        # DynamoDB dependency; deployed environments always configure a pool.
        return
    account_sub = claims.get("sub")
    if not isinstance(account_sub, str) or not account_sub:
        return
    now_ms = int(time.time() * 1000)
    try:
        users_table.update_item(
            Key={"sub": account_sub},
            UpdateExpression="SET updatedAt = :now, lastActiveAt = :now, expirationTime = :expiration_time",
            ConditionExpression=(
                "attribute_exists(#sub) AND "
                "(attribute_not_exists(lastActiveAt) OR lastActiveAt < :refresh_before)"
            ),
            ExpressionAttributeNames={"#sub": "sub"},
            ExpressionAttributeValues={
                ":now": now_ms,
                ":refresh_before": now_ms - (ACTIVITY_REFRESH_INTERVAL_SECONDS * 1000),
                ":expiration_time": int(time.time()) + ACCOUNT_RETENTION_SECONDS,
            },
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
            logger.warning("Unable to refresh account retention: %s", type(error).__name__)
    except Exception:
        # Activity refresh is a lifecycle enhancement, never a reason to make
        # a successfully authenticated game request unavailable.
        logger.exception("Unable to refresh account retention")

def claim_anonymous_user_id(owner_sub: str, anonymous_user_id: str) -> None:
    """Atomically link an anonymous_user_id to a user; reject a conflicting owner.

    A single-table claim-lock item (sub = "anon#<id>") makes the link
    idempotent for the same owner and safely rejects a device/account that
    already claimed the same anonymous activity under a different account.
    """
    claim_key = f"anon#{anonymous_user_id}"
    now = int(time.time() * 1000)
    expiration_time = int(time.time()) + ACCOUNT_RETENTION_SECONDS
    try:
        users_table.put_item(
            Item={"sub": claim_key, "ownerSub": owner_sub, "claimedAt": now},
            ConditionExpression="attribute_not_exists(#sub) OR ownerSub = :owner",
            ExpressionAttributeNames={"#sub": "sub"},
            ExpressionAttributeValues={":owner": owner_sub},
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            raise HTTPException(
                status_code=409,
                detail="This anonymous activity is already linked to a different account",
            )
        raise
    users_table.update_item(
        Key={"sub": owner_sub},
        UpdateExpression=(
            "ADD claimedAnonymousUserIds :ids "
            "SET updatedAt = :now, lastActiveAt = :now, expirationTime = :expiration_time"
        ),
        ExpressionAttributeValues={
            ":ids": {anonymous_user_id},
            ":now": now,
            ":expiration_time": expiration_time,
        },
    )


def require_anonymous_user_id(request: Request) -> str:
    """Every Moral Duel endpoint works without login; it only needs the
    existing anonymous identity header, never an auth token."""
    anonymous_user_id = request.headers.get("X-Anonymous-User-Id")
    if not anonymous_user_id:
        raise HTTPException(status_code=400, detail="X-Anonymous-User-Id header is required")
    return anonymous_user_id


def generate_public_token(byte_length: int = 16) -> str:
    """Cryptographically random, non-enumerable, URL-safe token."""
    return secrets.token_urlsafe(byte_length)


def _build_profile_og_html(public_id: str, archetype: dict[str, Any], language: str) -> str:
    """Static, bot-only HTML snapshot for /p/:publicId (TASK-30/113).

    Mirrors the meta tags PublicProfileScreen/SEO.jsx render client-side, so
    link-preview bots that never execute JS (WhatsApp/Facebook/Twitter/etc.)
    see the same personalized title/description a real visitor eventually
    would. CloudFront only routes known bot user agents here
    (frontend/terraform/functions/og-bot-router.js); everyone else gets the
    normal SPA and this file is never seen.
    """
    name = html.escape(archetype.get("name", "Moral Torture Machine"))
    share_phrase = html.escape(archetype.get("sharePhrase", ""))
    title = f"{name} - Moral Torture Machine"
    full_title = html.escape(f"{title} | Moral Torture Machine")
    profile_url = f"https://moraltorturemachine.com/p/{public_id}"
    locale = "it_IT" if language == "it" else "en_US"
    alt_locale = "en_US" if language == "it" else "it_IT"
    lang_attr = "it" if language == "it" else "en"
    og_image = "https://moraltorturemachine.com/og-image.png"

    return f"""<!DOCTYPE html>
<html lang="{lang_attr}">
<head>
<meta charset="UTF-8">
<title>{full_title}</title>
<meta name="robots" content="noindex, nofollow">
<link rel="canonical" href="{profile_url}">
<meta property="og:type" content="website">
<meta property="og:url" content="{profile_url}">
<meta property="og:title" content="{full_title}">
<meta property="og:description" content="{share_phrase}">
<meta property="og:image" content="{og_image}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{html.escape(title)}">
<meta property="og:site_name" content="Moral Torture Machine">
<meta property="og:locale" content="{locale}">
<meta property="og:locale:alternate" content="{alt_locale}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:url" content="{profile_url}">
<meta name="twitter:title" content="{full_title}">
<meta name="twitter:description" content="{share_phrase}">
<meta name="twitter:image" content="{og_image}">
<meta http-equiv="refresh" content="0; url={profile_url}">
</head>
<body>
<p>{name}</p>
<p>{share_phrase}</p>
<p><a href="{profile_url}">{profile_url}</a></p>
</body>
</html>"""


def _write_profile_og_html(public_id: str, archetype: dict[str, Any], language: str) -> None:
    """Best-effort: a failed write here must never break profile creation."""
    try:
        body = _build_profile_og_html(public_id, archetype, language)
        s3_client.put_object(
            Bucket=FRONTEND_BUCKET_NAME,
            Key=f"og/profiles/{public_id}.html",
            Body=body.encode("utf-8"),
            ContentType="text/html; charset=utf-8",
            CacheControl="public, max-age=300",
        )
    except Exception:
        logger.exception("Unable to write bot-preview OG HTML for profile %s", public_id)


def _delete_profile_og_html(public_ids: list[str]) -> None:
    """Remove the link previews of deleted profiles (TASK-398).

    Best-effort like the write: a failure must not stop an account deletion,
    and the bucket expires whatever is left after PROFILE_RETENTION_SECONDS.
    """
    for public_id in public_ids:
        try:
            s3_client.delete_object(
                Bucket=FRONTEND_BUCKET_NAME,
                Key=f"og/profiles/{public_id}.html",
            )
        except Exception:
            logger.exception("Unable to delete a profile's bot-preview OG HTML")


def create_moral_profile(anonymous_user_id: str, answers: list, language: str) -> dict[str, Any]:
    """Persist a shareable moral profile (TASK-28) from a completed test.

    Reuses the same deterministic archetype engine as /analyze-results.
    Archetypes/compatibility never depend on AI, so this never calls Groq.
    """
    dimension_answers = [answer.chosenValues for answer in answers]
    averages = compute_dimension_averages(dimension_answers)
    archetype = assign_archetype(averages, language=language)
    dilemma_base_ids = [answer.dilemmaBaseId for answer in answers]

    public_id = generate_public_token()
    now = int(time.time() * 1000)
    expiration_time = int(time.time()) + PROFILE_RETENTION_SECONDS
    moral_profiles_table.put_item(Item={
        "publicId": public_id,
        "ownerAnonymousUserId": anonymous_user_id,
        "dimensionAverages": json.dumps(averages, separators=(",", ":")),
        "archetypeId": archetype["archetypeId"],
        "archetypesVersion": archetype["archetypesVersion"],
        "dilemmaBaseIds": dilemma_base_ids,
        "language": language,
        "createdAt": now,
        "lastAccessedAt": now,
        "expirationTime": expiration_time,
    })
    _write_profile_og_html(public_id, archetype, language)
    return {
        "publicId": public_id,
        "averages": averages,
        "dilemmaBaseIds": dilemma_base_ids,
        "language": language,
        **archetype,
    }


def get_profile_or_404(public_id: str) -> dict[str, Any]:
    response = moral_profiles_table.get_item(Key={"publicId": public_id})
    item = response.get("Item")
    if not item:
        raise HTTPException(status_code=404, detail="Profile not found")
    expiration_time = item.get("expirationTime")
    if expiration_time is not None and int(expiration_time) <= int(time.time()):
        # DynamoDB TTL is asynchronous. Enforce the retention boundary in the
        # read path so an expired profile is never served while its TTL delete
        # is still pending.
        try:
            moral_profiles_table.delete_item(Key={"publicId": public_id})
        except Exception:
            logger.exception("Unable to immediately remove expired moral profile")
        raise HTTPException(status_code=404, detail="Profile not found")
    if not _touch_profile_activity(public_id):
        # A concurrent TTL/sweep/delete can remove a profile after GetItem.
        # Never recreate a partial record just because someone followed an old
        # unlisted link.
        raise HTTPException(status_code=404, detail="Profile not found")
    return item


def _touch_profile_activity(public_id: str) -> bool:
    """Refresh retention for a successfully used profile without recreating it.

    A profile participates in social flow reads as well as its own public
    route. DynamoDB TTL is asynchronous, so require the existing primary key
    on the touch to avoid reintroducing data after a concurrent deletion.
    """
    try:
        now_ms = int(time.time() * 1000)
        moral_profiles_table.update_item(
            Key={"publicId": public_id},
            UpdateExpression="SET lastAccessedAt = :now, expirationTime = :expiration_time",
            ConditionExpression="attribute_exists(publicId)",
            ExpressionAttributeValues={
                ":now": now_ms,
                ":expiration_time": int(time.time()) + PROFILE_RETENTION_SECONDS,
            },
        )
        return True
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        logger.warning("Unable to refresh profile retention: %s", type(error).__name__)
    except Exception:
        # A transient refresh failure must not make a still-live shared result
        # unavailable. The next successful use or daily sweep will retry.
        logger.exception("Unable to refresh profile retention")
    return True


def get_latest_profile_for_anonymous_user(anonymous_user_id: str) -> dict[str, Any] | None:
    items = _query_all(
        moral_profiles_table,
        IndexName="OwnerIndex",
        KeyConditionExpression="ownerAnonymousUserId = :owner",
        ExpressionAttributeValues={":owner": anonymous_user_id},
        ScanIndexForward=False,
    )
    now_seconds = int(time.time())
    for item in items:
        expiration_time = item.get("expirationTime")
        if expiration_time is None or int(expiration_time) > now_seconds:
            if _touch_profile_activity(item["publicId"]):
                return item
            continue
        try:
            moral_profiles_table.delete_item(Key={"publicId": item["publicId"]})
        except Exception:
            logger.exception("Unable to immediately remove expired moral profile")
    return None


def _has_prior_profile(anonymous_user_id: str, exclude_public_id: str | None = None) -> bool:
    """TASK-136: true if this anon id already owns a moral profile other than
    exclude_public_id - the signal used to detect a second-or-later Moral
    Duel interaction. Reuses the existing OwnerIndex GSI (no new table/index,
    no Scan): a profile is only ever created by the 'challenge a friend'
    action or by an invitee's submit, so owning any profile besides the one
    just made for the current action means this is not the caller's first
    Duel interaction."""
    response = moral_profiles_table.query(
        IndexName="OwnerIndex",
        KeyConditionExpression="ownerAnonymousUserId = :owner",
        ExpressionAttributeValues={":owner": anonymous_user_id},
        ProjectionExpression="publicId, expirationTime",
        Limit=5,
    )
    now_seconds = int(time.time())
    for item in response.get("Items", []):
        if item.get("publicId") == exclude_public_id:
            continue
        expiration_time = item.get("expirationTime")
        if expiration_time is not None and int(expiration_time) <= now_seconds:
            # Do not let a TTL lag turn an expired profile into a repeat-duel
            # login requirement. The daily retention sweep remains the
            # backstop; this removes it promptly when encountered.
            try:
                moral_profiles_table.delete_item(Key={"publicId": item["publicId"]})
            except Exception:
                logger.exception("Unable to immediately remove expired moral profile")
            continue
        return True
    return False


def _raise_login_required(request: Request) -> None:
    """The TASK-136/ADR-063 mandatory-login gate: a known, UI-handled 401
    (ChallengeCompareScreen.jsx and friends render a login CTA for it, never
    a generic error), not an operational error - flag the request so
    notify_ops_of_errors (TASK-104/ADR-045) skips its ops alert for this one
    specific expected outcome instead of emailing/persisting it every time
    (TASK-140)."""
    request.state.expected_business_error = True
    raise HTTPException(status_code=401, detail="login_required")


def require_authenticated_for_repeat_duel(request: Request, anonymous_user_id: str, exclude_public_id: str | None = None) -> None:
    """TASK-136: the first Moral Duel challenge/join stays fully anonymous
    (doc-2 social MVP definition of done, TASK-14 AC1); from the second one
    on, continuing requires an account - the concrete, higher-pressure login
    gate that a dismissible prompt alone couldn't provide.

    Implemented at the user's explicit request despite an open risk: Android
    native login (TASK-18/TASK-86) is code-complete but was never verified
    end-to-end on a device in the backlog, and the CI pipeline that builds
    the distributed Android APK was found to omit the Cognito env vars
    entirely (fixed in this same change, see deploy.yml) - so no Android
    build before this fix could have shown a working login button at all.
    Until an Android device confirms sign-in actually completes there,
    an Android player who reaches their second Duel interaction may be
    unable to authenticate and therefore unable to continue - a real
    product regression on that platform, not merely a hypothetical one.
    Kept as a single choke point so the gate can be disabled or scoped to
    web-only in one place if device verification surfaces a problem."""
    if not _has_prior_profile(anonymous_user_id, exclude_public_id=exclude_public_id):
        return
    if get_optional_user(request) is None:
        _raise_login_required(request)


def get_challenge_or_404(token: str) -> dict[str, Any]:
    response = challenges_table.get_item(Key={"challengeToken": token})
    item = response.get("Item")
    if not item:
        raise HTTPException(status_code=404, detail="Challenge not found")
    return item


def ensure_challenge_is_actionable(challenge: dict[str, Any]) -> None:
    """Distinguish revoked/expired from other errors, per TASK-35 AC2."""
    if challenge["status"] == "revoked":
        raise HTTPException(status_code=410, detail="This challenge has been revoked")
    expiration = challenge.get("expirationTime")
    if expiration and int(time.time()) > int(expiration):
        raise HTTPException(status_code=410, detail="This challenge has expired")


def get_participant(token: str, role: str) -> dict[str, Any] | None:
    response = challenge_participants_table.get_item(Key={"challengeToken": token, "role": role})
    return response.get("Item")


# TASK-391/ADR-170: one Duel link can be played by a whole group chat. The
# first guest plays the challenge itself; each further guest gets a sibling
# challenge against the same creator, with the same dilemmas and the same
# expiry. The cap bounds what a single link can write to DynamoDB.
GROUP_DUEL_MAX_GUESTS = 50
GROUP_DUEL_RESULT_ROLE_PREFIX = "guest#"


def _group_duel_token(root_token: str, anonymous_user_id: str) -> str:
    """Token of one guest's sibling challenge. Derived, so reopening the link
    always finds the same sibling without storing a lookup row. Nobody can
    guess it: it takes the link's own 128-bit token and the guest's private
    anonymous id, and neither can be read back from the result."""
    digest = hmac.new(
        root_token.encode("utf-8"), anonymous_user_id.encode("utf-8"), hashlib.sha256,
    ).digest()
    return b64urlencode(digest[:16])


def _guest_own_duel_token(token: str, anonymous_user_id: str) -> str:
    """TASK-403: token of the one challenge a guest can start without an
    account. Derived like _group_duel_token, so tapping twice, or coming back
    later, finds the same link instead of creating another. The prefix keeps
    it apart from that guest's sibling challenge under the same link."""
    return _group_duel_token(token, f"own:{anonymous_user_id}")


def _group_duel_root(challenge: dict[str, Any]) -> dict[str, Any] | None:
    """The challenge whose link started the group (itself, unless it is a
    sibling). None once the original has been deleted."""
    root_token = challenge.get("groupToken")
    if not root_token:
        return challenge
    return challenges_table.get_item(Key={"challengeToken": root_token}).get("Item")


def _group_duel_is_joinable(root: dict[str, Any] | None) -> bool:
    if not root or root["status"] == "revoked":
        return False
    expiration = root.get("expirationTime")
    if expiration and int(time.time()) > int(expiration):
        return False
    # The first guest is not in the counter, only the siblings are.
    return int(root.get("groupGuestCount", 0)) + 1 < GROUP_DUEL_MAX_GUESTS


def _find_own_group_duel(root: dict[str, Any], anonymous_user_id: str) -> dict[str, Any] | None:
    """The challenge this guest already plays (or played) in the group."""
    first_guest = get_participant(root["challengeToken"], "invitee")
    if first_guest and first_guest.get("anonymousUserId") == anonymous_user_id:
        return root
    return challenges_table.get_item(
        Key={"challengeToken": _group_duel_token(root["challengeToken"], anonymous_user_id)},
    ).get("Item")


def _put_if_absent(dynamodb_table, item: dict[str, Any]) -> bool:
    """False when the row was already there, so a retried join is harmless."""
    try:
        dynamodb_table.put_item(Item=item, ConditionExpression="attribute_not_exists(challengeToken)")
        return True
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        raise


def _join_group_duel(
    request: Request, challenge: dict[str, Any], creator_participant: dict[str, Any], anonymous_user_id: str,
) -> dict[str, Any]:
    """Give this guest their own sibling of a link somebody else already took."""
    root = _group_duel_root(challenge)
    if not root:
        raise HTTPException(status_code=404, detail="Challenge not found")
    ensure_challenge_is_actionable(root)

    own = _find_own_group_duel(root, anonymous_user_id)
    if own:
        if own["status"] == "completed":
            request.state.expected_business_error = True
            raise HTTPException(status_code=409, detail="You already completed this challenge")
        return own

    if not _group_duel_is_joinable(root):
        request.state.expected_business_error = True
        raise HTTPException(status_code=409, detail="challenge_full")

    root_token = root["challengeToken"]
    now = int(time.time() * 1000)
    expires_at = root.get("expirationTime")
    sibling = {
        "challengeToken": _group_duel_token(root_token, anonymous_user_id),
        "creatorProfileId": creator_participant["profilePublicId"],
        "dilemmaBaseIds": root["dilemmaBaseIds"],
        "language": root["language"],
        "status": "joined",
        "createdAt": now,
        "expirationTime": expires_at,
        "groupToken": root_token,
    }
    _put_if_absent(challenge_participants_table, {
        "challengeToken": sibling["challengeToken"],
        "role": "creator",
        "anonymousUserId": creator_participant["anonymousUserId"],
        "profilePublicId": creator_participant["profilePublicId"],
        "submittedAt": now,
        "expirationTime": expires_at,
        "groupToken": root_token,
    })
    _put_if_absent(challenge_participants_table, {
        "challengeToken": sibling["challengeToken"],
        "role": "invitee",
        "anonymousUserId": anonymous_user_id,
        "joinedAt": now,
        "expirationTime": expires_at,
        "groupToken": root_token,
    })
    # Written last: once the challenge exists, both participant rows do too.
    if not _put_if_absent(challenges_table, sibling):
        return sibling
    counter = challenges_table.update_item(
        Key={"challengeToken": root_token},
        UpdateExpression="ADD groupGuestCount :one",
        ConditionExpression="attribute_exists(challengeToken)",
        ExpressionAttributeValues={":one": 1},
        ReturnValues="UPDATED_NEW",
    )
    return {**sibling, "guestNumber": int(counter["Attributes"]["groupGuestCount"]) + 1}


def _record_group_duel_result(challenge: dict[str, Any], averages: dict[str, float]) -> None:
    """Keep one row per finished guest under the link's own token, so the
    comparison page reads the whole group with a single Query. Holds the
    guest's dimension averages and no identity; best-effort, because the
    guest's submit has already succeeded."""
    try:
        token = challenge["challengeToken"]
        challenge_participants_table.put_item(Item={
            "challengeToken": challenge.get("groupToken") or token,
            "role": f"{GROUP_DUEL_RESULT_ROLE_PREFIX}{token}",
            "dimensionAverages": json.dumps(averages, separators=(",", ":")),
            "completedAt": int(time.time() * 1000),
            "expirationTime": challenge.get("expirationTime"),
        })
    except Exception:
        logger.exception("Could not record the group Duel result")


def _group_duel_summary(
    challenge: dict[str, Any], creator_averages: dict[str, float], is_creator: bool, language: str,
) -> dict[str, Any] | None:
    """How many guests finished this link and where the current one ranks by
    agreement with the creator. Only the creator gets the list of guests: a
    guest sees a position and a total, never somebody else's result."""
    try:
        token = challenge["challengeToken"]
        rows = challenge_participants_table.query(
            KeyConditionExpression="challengeToken = :token AND begins_with(#role, :prefix)",
            ExpressionAttributeNames={"#role": "role"},
            ExpressionAttributeValues={
                ":token": challenge.get("groupToken") or token,
                ":prefix": GROUP_DUEL_RESULT_ROLE_PREFIX,
            },
        )["Items"]
        guests = []
        for row in rows:
            averages = json.loads(row["dimensionAverages"])
            guests.append({
                "challengeToken": row["role"][len(GROUP_DUEL_RESULT_ROLE_PREFIX):],
                "averages": averages,
                "overallAgreementPct": compute_compatibility(creator_averages, averages)["overallAgreementPct"],
            })
        if len(guests) < 2:
            return None
        guests.sort(key=lambda guest: guest["overallAgreementPct"], reverse=True)
        current = next((guest for guest in guests if guest["challengeToken"] == token), None)
        summary: dict[str, Any] = {"guestCount": len(guests), "rank": None}
        if current:
            # Ties share the better position.
            summary["rank"] = 1 + sum(
                guest["overallAgreementPct"] > current["overallAgreementPct"] for guest in guests
            )
        if is_creator:
            summary["guests"] = []
            for guest in guests:
                archetype = assign_archetype(guest["averages"], language=language)
                summary["guests"].append({
                    "challengeToken": guest["challengeToken"],
                    "archetype": {"name": archetype["name"], "visual": archetype["visual"]},
                    "overallAgreementPct": guest["overallAgreementPct"],
                    "isCurrent": guest["challengeToken"] == token,
                })
        return summary
    except Exception:
        logger.exception("Could not build the group Duel summary")
        return None


def _network_fingerprint(ip_address: str | None) -> str | None:
    """Create a stable, non-reversible network pseudonym without storing the IP."""
    if not ip_address:
        return None
    try:
        pepper = get_analytics_fingerprint_secret()
    except HTTPException:
        # Analytics must keep working locally even when the production SSM secret
        # is intentionally absent. In that case no network-derived value is stored.
        return None
    return hmac.new(
        pepper.encode("utf-8"),
        ip_address.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:24]


TIME_ZONE_PATTERN = re.compile(r"^[A-Za-z0-9_+/-]{1,64}$")


def _normalize_time_zone(value: str | None) -> str | None:
    """Accept only a bounded IANA-style timezone; never infer it from an IP."""
    if not value:
        return None
    normalized = value.strip()
    return normalized if TIME_ZONE_PATTERN.fullmatch(normalized) else None

def track_analytics_event(
    session_id: str,
    action_type: str,
    action_data: dict | None = None,
    language: str = "en",
    user_agent: str | None = None,
    ip_address: str | None = None,
    anonymous_user_id: str | None = None,
    install_id: str | None = None,
    platform: str | None = None,
    app_version: str | None = None,
    client_language: str | None = None,
    time_zone: str | None = None,
) -> None:
    """
    Track user analytics event to DynamoDB

    Args:
        session_id: Unique session identifier (from client or generated)
        action_type: Type of action (e.g., 'dilemma_fetched', 'vote_cast', 'results_analyzed')
        action_data: Additional data about the action
        language: User's selected language
        user_agent: User's browser/client information
        ip_address: User's IP address (hashed for privacy)
    """
    try:
        timestamp = int(time.time() * 1000)  # Milliseconds since epoch

        expiration_time = int(time.time()) + ANALYTICS_RAW_RETENTION_SECONDS

        network_fingerprint = _network_fingerprint(ip_address)

        normalized_client_language = (client_language or "").strip().lower()
        resolved_language = (
            normalized_client_language
            if normalized_client_language.isalpha() and len(normalized_client_language) <= 10
            else language.lower()
        )
        event_data = {
            'sessionId': session_id,
            'timestamp': timestamp,
            'actionType': action_type,
            'language': resolved_language,
            'expirationTime': expiration_time,
            # TASK-300.3/ADR-137: sparse GSI hash key for the bounded-recent
            # Query abuseMonitoring/recentEvents use instead of a full Scan.
            'dayKey': _analytics_day_key(timestamp),
        }

        # Add optional fields
        if action_data:
            event_data['actionData'] = json.dumps(action_data)

        if user_agent:
            event_data['userAgent'] = user_agent[:200]  # Limit length

        if network_fingerprint:
            event_data['networkFingerprint'] = network_fingerprint

        if anonymous_user_id:
            event_data['anonymousUserId'] = anonymous_user_id[:100]

        if install_id:
            event_data['installId'] = install_id[:100]

        if platform in {"web", "android", "ios", "unknown"}:
            event_data['platform'] = platform

        if app_version:
            event_data['appVersion'] = app_version[:30]

        normalized_time_zone = _normalize_time_zone(time_zone)
        if normalized_time_zone:
            event_data['timeZone'] = normalized_time_zone

        # Write to DynamoDB asynchronously (fire and forget)
        analytics_table.put_item(Item=event_data)

        # TASK-300.1/300.2/ADR-137: contribute this event to its day's
        # write-time aggregate (both scalar counters and identity Sets),
        # computed from the exact same normalized shape the read path
        # (build_analytics_overview) already relies on.
        normalized_event = normalize_analytics_event(event_data, "legacy")
        _apply_daily_aggregate_increments(
            _analytics_aggregate_key(
                _analytics_day_key(normalized_event["occurredAt"]), normalized_event["identity"]
            ),
            _scalar_aggregate_increments(normalized_event),
            _set_aggregate_increments(normalized_event),
            expiration_time,
        )

        logger.info(f"Analytics event tracked: {action_type} for session {session_id[:8]}...")

    except Exception as e:
        # Don't fail the request if analytics tracking fails
        logger.error(f"Failed to track analytics event: {e!s}")

def extract_session_id(request: Request) -> str:
    """
    Extract the session ID from the X-Session-Id header, or generate a
    fresh one as a fallback for a client that didn't send it - this
    fallback value won't track across requests.
    """
    import uuid

    return request.headers.get("X-Session-Id") or str(uuid.uuid4())

def extract_client_analytics_context(request: Request) -> dict[str, str | None]:
    """Shared web/native metadata for legacy server-side events."""
    return {
        "anonymous_user_id": request.headers.get("X-Anonymous-User-Id"),
        "install_id": request.headers.get("X-Install-Id"),
        "platform": request.headers.get("X-Client-Platform"),
        "app_version": request.headers.get("X-App-Version"),
        "client_language": request.headers.get("X-Client-Language"),
        "time_zone": request.headers.get("X-Time-Zone"),
    }

# Pydantic models with input validation
class VoteRequest(BaseModel):
    id: str = Field(..., alias="_id", description="Dilemma ID", min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')
    vote: str = Field(..., description="Vote type: 'yes' or 'no'", pattern=r'^(yes|no)$')

    model_config = {
        "populate_by_name": True
    }

class DilemmaResponse(BaseModel):
    id: str = Field(..., alias="_id")
    baseId: str | None = None
    dilemma: str
    firstAnswer: str
    secondAnswer: str
    teaseOption1: str
    teaseOption2: str
    firstAnswerEmpathy: float
    firstAnswerIntegrity: float
    firstAnswerResponsibility: float
    firstAnswerJustice: float
    firstAnswerAltruism: float
    firstAnswerHonesty: float
    secondAnswerEmpathy: float
    secondAnswerIntegrity: float
    secondAnswerResponsibility: float
    secondAnswerJustice: float
    secondAnswerAltruism: float
    secondAnswerHonesty: float
    yesCount: int = 0
    noCount: int = 0

    model_config = {
        "populate_by_name": True,
        "by_alias": True
    }

class DilemmaWithChoice(BaseModel):
    dilemma: str = Field(..., description="The dilemma text")
    firstAnswer: str = Field(..., description="First answer option")
    secondAnswer: str = Field(..., description="Second answer option")
    chosenAnswer: str = Field(..., description="The answer the user chose")
    chosenValues: dict[str, float] = Field(..., description="Moral values of the chosen answer")

class AnalyzeResultsRequest(BaseModel):
    answers: list[dict[str, float]] = Field(..., description="List of moral category scores from user's answers")
    dilemmasWithChoices: list[DilemmaWithChoice] | None = Field(default=[], description="List of dilemmas with user's choices")

class ClaimAnonymousDataRequest(BaseModel):
    anonymousUserId: str = Field(..., min_length=1, max_length=100)

class DilemmaAnswer(BaseModel):
    dilemmaBaseId: str = Field(..., min_length=1, max_length=100)
    chosenValues: dict[str, float] = Field(..., max_length=12)

class CreateProfileRequest(BaseModel):
    answers: list[DilemmaAnswer] = Field(..., min_length=1, max_length=20)
    language: str = Field(default="en", min_length=2, max_length=10, pattern=r'^[a-zA-Z]+$')

class CreateChallengeRequest(BaseModel):
    profilePublicId: str | None = Field(default=None, min_length=1, max_length=64)

class SubmitChallengeRequest(BaseModel):
    answers: list[DilemmaAnswer] = Field(..., min_length=1, max_length=20)

class CreatePartyRoomRequest(BaseModel):
    displayName: str = Field(..., min_length=1, max_length=40)
    language: str = Field(default="en", min_length=2, max_length=10, pattern=r'^[a-zA-Z]+$')
    dilemmaCount: int = Field(
        default=PARTY_ROOM_DEFAULT_DILEMMAS,
        ge=PARTY_ROOM_MIN_DILEMMAS,
        le=PARTY_ROOM_MAX_DILEMMAS,
    )
    # TASK-291: an optional printed-gamebook chapter slug (e.g. "c1-party").
    # When present, it overrides dilemmaCount - the room's dilemma set comes
    # from that chapter's fixed, ordered list (resolved server-side via
    # _resolve_gamebook_slug) instead of a random sample, so a QR-scanning
    # table opens the exact dilemmas printed on the page.
    chapterSlug: str | None = Field(default=None, min_length=1, max_length=64)

class JoinPartyRoomRequest(BaseModel):
    displayName: str = Field(..., min_length=1, max_length=40)

class SubmitPartyVoteRequest(BaseModel):
    choice: str = Field(..., pattern=r'^(first|second)$')
    chosenValues: dict[str, float] = Field(..., max_length=12)


class DailyMoralCrimeVoteRequest(BaseModel):
    """The Daily deliberately has exactly two choices and never receives
    scoring values: participation must not affect the moral archetype."""
    dayKey: str = Field(..., min_length=10, max_length=10, pattern=r'^\d{4}-\d{2}-\d{2}$')
    choice: str = Field(..., pattern=r'^(first|second)$')


class PushSubscribeRequest(BaseModel):
    """One device's push registration (TASK-274). web_push carries the
    browser PushSubscription's own fields; fcm carries the native token -
    exactly one of the two shapes is required, enforced in the endpoint
    since it depends on which `channel` was sent."""
    channel: str = Field(..., pattern=r'^(web_push|fcm)$')
    endpoint: str | None = Field(default=None, min_length=1, max_length=2000)
    p256dh: str | None = Field(default=None, min_length=1, max_length=200)
    auth: str | None = Field(default=None, min_length=1, max_length=200)
    fcmToken: str | None = Field(default=None, min_length=1, max_length=500)
    # TASK-375: what this device wants to hear about. Subscribing again with
    # another topic adds to the set, it never replaces it.
    topic: str = Field(default="duel", pattern=r'^(duel|daily)$')
    # Minutes ahead of UTC on the device right now (Rome in summer is 120).
    # Used only to keep the Daily push inside waking hours; a tz database is
    # not reliably present on Lambda, and an offset is all that is needed.
    utcOffsetMinutes: int | None = Field(default=None, ge=-840, le=840)


class PushUnsubscribeRequest(BaseModel):
    channel: str = Field(..., pattern=r'^(web_push|fcm)$')
    endpoint: str | None = Field(default=None, min_length=1, max_length=2000)
    fcmToken: str | None = Field(default=None, min_length=1, max_length=500)
    # Without a topic the whole registration goes (the original behaviour).
    topic: str | None = Field(default=None, pattern=r'^(duel|daily)$')


class PushStatusRequest(BaseModel):
    channel: str = Field(..., pattern=r'^(web_push|fcm)$')
    endpoint: str | None = Field(default=None, min_length=1, max_length=2000)
    fcmToken: str | None = Field(default=None, min_length=1, max_length=500)
    utcOffsetMinutes: int | None = Field(default=None, ge=-840, le=840)


class PushOpenedRequest(BaseModel):
    campaign: str = Field(..., pattern=r'^[a-z][a-z0-9_]{1,39}$')

# TASK-65: value-level PII guard for analytics properties, independent of
# the property key name (see validate_properties below).
_EMAIL_LIKE_PATTERN = re.compile(r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
_JWT_LIKE_PATTERN = re.compile(r'^[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}$')
_ATTRIBUTION_VALUE_PATTERN = re.compile(r'^[A-Za-z0-9._+-]{1,120}$')
_TIME_ZONE_PATTERN = re.compile(r'^[A-Za-z0-9_+/-]+$')
_IDENTIFYING_ANALYTICS_PROPERTY_KEYS = {
    "anonymous_user_id",
    "install_id",
    "session_id",
    "public_id",
    "profile_id",
    "room_code",
    "previous_room_code",
}


class GamebookWaitlistRequest(BaseModel):
    """TASK-281: Early Bird waitlist signup for the physical gamebook demand
    smoke test on ResultsScreen. Reuses the same shape as _EMAIL_LIKE_PATTERN
    rather than adding an email-validator dependency for one field."""
    email: str = Field(..., min_length=5, max_length=254, pattern=_EMAIL_LIKE_PATTERN.pattern)


class AnalyticsEvent(BaseModel):
    eventId: str = Field(
        ...,
        min_length=36,
        max_length=36,
        pattern=r'^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'
    )
    eventName: str = Field(..., min_length=2, max_length=64, pattern=r'^[a-z][a-z0-9_]+$')
    occurredAt: int = Field(..., ge=1577836800000, le=4102444800000)
    schemaVersion: int = Field(default=1, ge=1, le=10)
    anonymousUserId: str = Field(..., min_length=1, max_length=100)
    sessionId: str = Field(..., min_length=1, max_length=100)
    installId: str | None = Field(default=None, max_length=100)
    platform: str = Field(default="unknown", pattern=r'^(web|android|ios|unknown)$')
    appVersion: str = Field(default="unknown", min_length=1, max_length=32)
    language: str = Field(default="en", min_length=2, max_length=10, pattern=r'^[a-zA-Z]+$')
    # TASK-230: no Field-level pattern/max_length for timeZone/referrer - a
    # Field-level constraint failure on one event still fails the whole
    # `events` list as a single Pydantic model, dropping every other valid
    # event in the same batch (up to 25) along with it. Both fields are
    # optional attribution data, so an invalid value is normalized to None
    # by the field_validators below instead.
    timeZone: str | None = Field(default=None)
    referrer: str | None = Field(default=None)
    utm: dict[str, str] = Field(default_factory=dict)
    properties: dict[str, Any] = Field(default_factory=dict)

    @field_validator("utm")
    @classmethod
    def validate_utm(cls, value: dict[str, str]) -> dict[str, str]:
        allowed_keys = {"utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term"}
        if len(value) > len(allowed_keys):
            raise ValueError("Too many UTM parameters")
        for key, item in value.items():
            if (
                key not in allowed_keys
                or not isinstance(item, str)
                or not _ATTRIBUTION_VALUE_PATTERN.fullmatch(item)
            ):
                raise ValueError("Invalid UTM parameter")
        return value

    @field_validator("referrer")
    @classmethod
    def validate_referrer(cls, value: str | None) -> str | None:
        """Keep attribution at origin granularity, never a link path/query.

        TASK-230: normalizes an invalid referrer to None instead of raising -
        found via /ops-alerts-sweep (TASK-198) that this was, by far, the
        dominant cause of POST /analytics/events 422s (~80%), most likely a
        non-http(s) document.referrer scheme in an Android WebView context.
        Referrer is optional attribution data; losing one malformed value is
        far better than dropping the whole batch it arrived in."""
        if value is None:
            return value
        if len(value) > 500:
            logger.info("Dropped analytics referrer: exceeded max length")
            return None
        parsed = urlparse(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.path not in {"", "/"}
            or parsed.params
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            logger.info("Dropped analytics referrer: not an http(s) origin")
            return None
        return f"{parsed.scheme}://{parsed.netloc}"

    @field_validator("timeZone")
    @classmethod
    def validate_time_zone(cls, value: str | None) -> str | None:
        """TASK-230: normalizes an invalid timeZone to None instead of
        rejecting the request - found via /ops-alerts-sweep (TASK-198) as
        the second most common POST /analytics/events 422 cause (~20%),
        most likely an offset-style string (e.g. 'GMT+03:00') rather than an
        IANA zone name on some Android WebViews. Optional attribution data;
        same fail-soft treatment as referrer above, for the same reason."""
        if value is None:
            return value
        if len(value) > 64 or not _TIME_ZONE_PATTERN.fullmatch(value):
            logger.info("Dropped analytics timeZone: invalid format")
            return None
        return value

    @field_validator("properties")
    @classmethod
    def validate_properties(cls, value: dict[str, Any]) -> dict[str, Any]:
        # TASK-200: "token" here also (deliberately) catches challenge_token,
        # not just auth/access/jwt tokens - a Duel invite token is a
        # shareable-but-non-enumerable identifier, same privacy class as
        # room_code/public_id in _IDENTIFYING_ANALYTICS_PROPERTY_KEYS above,
        # so it must never appear in analytics properties either. Decided
        # 2026-09-02: stays excluded, not promoted to an allowed key.
        forbidden_tokens = {"email", "password", "token", "secret", "ip", "analysis"}
        forbidden_keys = {
            "dilemma_text",
            "answer_text",
            "ip_address",
            "hashed_ip",
            *_IDENTIFYING_ANALYTICS_PROPERTY_KEYS,
        }
        if len(value) > 20:
            raise ValueError("Too many analytics properties")

        for key, item in value.items():
            normalized_key = key.lower()
            key_tokens = set(normalized_key.split("_"))
            if (
                len(key) > 64
                or normalized_key in forbidden_keys
                or key_tokens.intersection(forbidden_tokens)
            ):
                raise ValueError("Forbidden analytics property")
            if not isinstance(item, (str, int, float, bool)) or isinstance(item, (dict, list)):
                raise ValueError("Analytics properties must be scalar values")
            if isinstance(item, str):
                if len(item) > 200:
                    raise ValueError("Analytics property is too long")
                # TASK-65 defense in depth: the key-name check above only
                # catches a property named e.g. "email"; this also rejects
                # an innocuously-named property (e.g. "note") whose *value*
                # is an email address or a JWT/bearer-token-shaped string,
                # so an accidental frontend bug can't leak PII into the
                # event store just because the field name looked safe.
                if _EMAIL_LIKE_PATTERN.match(item) or _JWT_LIKE_PATTERN.match(item):
                    raise ValueError("Analytics property value looks like PII or a token")

        if len(json.dumps(value)) > 4096:
            raise ValueError("Analytics properties payload is too large")
        return value

class AnalyticsBatchRequest(BaseModel):
    events: list[AnalyticsEvent] = Field(..., min_length=1, max_length=25)

# Helper function to call Groq API with model fallback
def call_groq_api_with_fallback(payload: dict, api_key: str, operation: str = "API call") -> dict:
    """
    Call Groq API with automatic model fallback on rate limits.
    Tries each model in MODEL_FALLBACK_CHAIN until one succeeds.

    Args:
        payload: The API request payload (will be modified with different models)
        api_key: Groq API key
        operation: Description of the operation for logging

    Returns:
        API response JSON

    Raises:
        HTTPException: If all models fail
    """
    api_url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    errors = []

    for model_index, model_name in enumerate(MODEL_FALLBACK_CHAIN):
        payload["model"] = model_name

        try:
            logger.info(f"{operation}: Trying model {model_index + 1}/{len(MODEL_FALLBACK_CHAIN)}: {model_name}")
            response = requests.post(api_url, headers=headers, json=payload, timeout=30)

            # Success - return immediately
            if response.status_code == 200:
                logger.info(f"{operation}: Success with model {model_name}")
                return response.json()

            # Rate limit - try next model
            if response.status_code == 429:
                try:
                    error_data = response.json()
                    error_msg = error_data.get('error', {}).get('message', 'Rate limit exceeded')
                    logger.warning(f"{operation}: Rate limit on {model_name}: {error_msg}")
                    errors.append(f"{model_name}: {error_msg[:100]}")
                except:
                    logger.warning(f"{operation}: Rate limit on {model_name}")
                    errors.append(f"{model_name}: Rate limit exceeded")
                continue

            # Other error - try next model
            logger.warning(f"{operation}: Model {model_name} failed with status {response.status_code}")
            errors.append(f"{model_name}: HTTP {response.status_code}")
            continue

        except requests.exceptions.Timeout:
            logger.warning(f"{operation}: Timeout on model {model_name}")
            errors.append(f"{model_name}: Timeout")
            continue
        except Exception as e:
            logger.warning(f"{operation}: Exception on model {model_name}: {e!s}")
            errors.append(f"{model_name}: {str(e)[:50]}")
            continue

    # All models failed
    logger.error(f"{operation}: All {len(MODEL_FALLBACK_CHAIN)} models failed")
    error_summary = "; ".join(errors[:5])  # Show first 5 errors
    raise HTTPException(
        status_code=429,
        detail=f"All AI models are currently rate-limited. Please try again in a few minutes. ({error_summary})"
    )

# Helper function to convert Decimal to native types
def decimal_to_native(obj):
    """Convert DynamoDB Decimal types to native Python types"""
    if isinstance(obj, list):
        return [decimal_to_native(i) for i in obj]
    elif isinstance(obj, dict):
        return {k: decimal_to_native(v) for k, v in obj.items()}
    elif isinstance(obj, Decimal):
        if obj % 1 == 0:
            return int(obj)
        else:
            return float(obj)
    else:
        return obj

# Middleware for security headers
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["Content-Security-Policy"] = "default-src 'self'"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response

# Middleware for request logging with PII filtering
@app.middleware("http")
async def log_requests(request: Request, call_next):
    response = await call_next(request)
    logger.info(
        "Request completed: %s %s -> %s",
        request.method,
        _request_path_signature(request, response.status_code),
        response.status_code,
    )
    return response


def _consume_burst_window(
    bucket_key: str,
    limit: int,
    now_seconds: float | None = None,
) -> tuple[bool, int]:
    """Consume one slot in a per-container sliding window."""
    global _burst_request_count

    now_seconds = time.time() if now_seconds is None else now_seconds
    cutoff = now_seconds - 60
    with _burst_lock:
        window = _burst_windows[bucket_key]
        while window and window[0] <= cutoff:
            window.popleft()

        if len(window) >= limit:
            retry_after = max(1, ceil(window[0] + 60 - now_seconds))
            return False, retry_after

        window.append(now_seconds)
        _burst_request_count += 1

        # Lambda containers are reused. Periodically remove inactive identities so
        # a distributed scan cannot grow process memory indefinitely.
        if _burst_request_count % 1000 == 0:
            stale_keys = [
                key for key, values in _burst_windows.items()
                if not values or values[-1] <= cutoff
            ]
            for key in stale_keys:
                _burst_windows.pop(key, None)

        return True, 0


def _rate_limit_rules_for_request(method: str, path: str) -> list[tuple[str, int]]:
    """Return applicable zero-cost guard rules, ordered broadest to narrowest."""
    if not ABUSE_BURST_GUARD_ENABLED or method.upper() == "OPTIONS":
        return []

    rules = [("global", ABUSE_GLOBAL_REQUESTS_PER_MINUTE)]
    if path in {"/generate-dilemma", "/analyze-results"}:
        rules.append(("ai", ABUSE_AI_REQUESTS_PER_MINUTE))
    elif path == "/analytics/events":
        rules.append(("analytics_ingest", ABUSE_ANALYTICS_BATCHES_PER_MINUTE))
    elif path in {"/users/claim-anonymous-data", "/users/me", "/auth/me"}:
        rules.append(("auth_write", ABUSE_AUTH_WRITE_REQUESTS_PER_MINUTE))
    elif method.upper() == "POST" and (path == "/profiles" or path.startswith("/challenges")):
        rules.append(("duel_write", ABUSE_DUEL_WRITE_REQUESTS_PER_MINUTE))
    elif method.upper() == "GET" and (
        path.startswith(("/profiles/", "/challenges/")) or path == "/dilemmas/by-ids"
    ):
        rules.append(("public_read", ABUSE_PUBLIC_READ_REQUESTS_PER_MINUTE))
    elif path == "/daily-moral-crime" or path == "/daily-moral-crime/vote":
        # One Day has a single shared aggregate counter. Reuse the existing
        # write bucket for vote attempts rather than adding a new persistent
        # service or relaxing the global anonymous-abuse protection.
        rules.append((
            "duel_write" if method.upper() == "POST" else "public_read",
            ABUSE_DUEL_WRITE_REQUESTS_PER_MINUTE if method.upper() == "POST" else ABUSE_PUBLIC_READ_REQUESTS_PER_MINUTE,
        ))
    elif path == "/party-rooms" or path.startswith("/party-rooms/"):
        if method.upper() == "GET":
            rules.append(("party_room_poll", ABUSE_PARTY_ROOM_POLL_REQUESTS_PER_MINUTE))
        else:
            rules.append(("duel_write", ABUSE_DUEL_WRITE_REQUESTS_PER_MINUTE))
    elif path == "/health":
        rules.append(("health_check", ABUSE_HEALTH_CHECK_REQUESTS_PER_MINUTE))
    return rules


def _rate_limit_source(request: Request) -> str:
    """Hash the transient source used by the limiter; it is never logged or stored."""
    source = request.client.host if request.client else None
    if not source:
        source = (
            request.headers.get("X-Anonymous-User-Id")
            or request.headers.get("X-Session-Id")
            or "unknown"
        )
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _rate_limit_participant_source(request: Request) -> str:
    """TASK-132/ADR-069: Party Room poll key, adding the per-installation
    anonymous_user_id on top of the IP. Party Room is played by multiple
    people in the same room, often on the same WiFi/NAT, so the IP-only
    source makes them share one bucket and false-429 each other well below
    PARTY_ROOM_MAX_PARTICIPANTS. The IP is still part of the key (this is
    additive, not a replacement), so it does not on its own let a single
    network bypass rate limiting; every other rule keeps the IP-only source
    as its abuse backstop."""
    ip = request.client.host if request.client else "unknown"
    anonymous_user_id = request.headers.get("X-Anonymous-User-Id") or "unknown"
    return hashlib.sha256(f"{ip}:{anonymous_user_id}".encode()).hexdigest()


def _rate_limit_cors_headers(request: Request) -> dict[str, str]:
    origin = request.headers.get("Origin")
    if not origin or origin not in CORS_ALLOWED_ORIGINS:
        return {}
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Credentials": "true",
        "Vary": "Origin",
    }


@app.middleware("http")
async def enforce_zero_cost_burst_guard(request: Request, call_next):
    """Best-effort abuse guard scoped to each warm Lambda container."""
    rules = _rate_limit_rules_for_request(request.method, request.url.path)
    if not rules:
        return await call_next(request)

    # TASK-132/ADR-069: several distinct, legitimate Party Room participants
    # (same room, often same WiFi/NAT) are expected to share an IP, so every
    # rule that fires for a Party Room request ("global" plus "party_room_poll"
    # for polling, or "duel_write" for join/vote/advance/start) uses the
    # per-participant key instead of the IP-only one; every other request
    # keeps the IP-only source. TASK-290 extended this from GET-only polling
    # to the Party Room write endpoints, which shared the exact same
    # false-positive risk on the plain "duel_write" IP-only bucket.
    is_party_room_path = request.url.path == "/party-rooms" or request.url.path.startswith("/party-rooms/")
    uses_participant_source = is_party_room_path and any(
        rule_name in ("party_room_poll", "duel_write") for rule_name, _ in rules
    )
    source = (
        _rate_limit_participant_source(request)
        if uses_participant_source
        else _rate_limit_source(request)
    )
    for rule_name, limit in rules:
        allowed, retry_after = _consume_burst_window(f"{rule_name}:{source}", limit)
        if not allowed:
            logger.warning(
                "Burst guard rejected request: route=%s rule=%s retry_after=%s",
                _request_path_signature(request, 429),
                rule_name,
                retry_after,
            )
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Too many requests. Please retry shortly.",
                    "rule": rule_name,
                },
                headers={
                    "Retry-After": str(retry_after),
                    **_rate_limit_cors_headers(request),
                },
            )

    return await call_next(request)


def _should_notify_ops(status_code: int, path: str, now_seconds: float | None = None) -> bool:
    """One notification per (status_code, path) per cooldown window, per warm
    container - avoids flooding the owner's inbox from an ordinary burst of
    the same client error."""
    now_seconds = time.time() if now_seconds is None else now_seconds
    key = f"{status_code}:{path}"
    with _ops_notification_lock:
        last_sent = _ops_notification_last_sent.get(key)
        if last_sent is not None and now_seconds - last_sent < OPS_ERROR_NOTIFICATION_COOLDOWN_SECONDS:
            return False
        _ops_notification_last_sent[key] = now_seconds
        return True


def _request_path_signature(request: Request, status_code: int | None = None) -> str:
    """TASK-129: the matched route template (e.g. '/party-rooms/{room_code}')
    when the router resolved one, so distinct instances of the same endpoint
    (different room codes, profile ids, challenge tokens...) coalesce into one
    alert/email signature instead of one per literal path - otherwise the
    per-(status, path) cooldown from ADR-045 barely coalesces anything on
    parameterized routes. A 429 from enforce_zero_cost_burst_guard never
    reaches the router (it short-circuits before routing), so scope['route']
    is never set for it; fall back to the same rule name the burst guard
    itself used (e.g. 'party_room_poll'), which is already
    parameter-independent. A genuinely unmapped route is intentionally
    grouped as 'unmatched' rather than storing an arbitrary literal path,
    which may itself contain a user-supplied identifier."""
    route = request.scope.get("route")
    path_template = getattr(route, "path", None)
    if path_template:
        return path_template
    if status_code == 429:
        rules = _rate_limit_rules_for_request(request.method, request.url.path)
        if rules:
            return f"rate_limit:{rules[-1][0]}"
    return "unmatched"


def _record_ops_error_alert(method: str, status_code: int, path: str, path_signature: str, detail: str) -> None:
    """TASK-129: persist each alerted error to DynamoDB so past alerts can be
    found and triaged later (see the ops-alerts-sweep skill) instead of only
    ever existing as an email in the owner's inbox. Best-effort like the SNS
    publish below - a write failure here must never affect the response."""
    try:
        now = int(time.time())
        ops_error_alerts_table.put_item(Item={
            "alertId": secrets.token_hex(16),
            "statusCode": status_code,
            "method": method,
            "path": path,
            "pathSignature": path_signature,
            "detail": detail[:500],
            "occurredAt": datetime.now(timezone.utc).isoformat(),
            "expirationTime": now + OPS_ERROR_ALERT_TTL_SECONDS,
        })
    except Exception:
        logger.exception("Failed to persist ops error alert to DynamoDB")


def _should_email_ops(method: str, status_code: int, path_signature: str) -> bool:
    """TASK-399/ADR-174: email only what can mean the product is broken.

    A server error always does. So can a refused write on a real route: the
    TASK-193/212 regressions were a 400 and a 404 on POST /challenges. The
    rest is players and bots behaving normally (a mistyped room code, a
    latecomer, a probe on a path that does not exist) and stays in the table.
    """
    if status_code >= 500:
        return True
    return (
        status_code in (400, 404, 422)
        and method in ("POST", "PUT", "PATCH", "DELETE")
        and path_signature != "unmatched"
    )


def _notify_ops_of_error(request: Request, status_code: int, detail: str) -> None:
    """Best-effort DynamoDB record for a 4xx/5xx response, plus an SNS email
    when _should_email_ops says so (TASK-104/129/399). Reuses the ops_alerts topic
    (ADR-031/backend/terraform/observability.tf); a failure here must never
    affect the response already produced."""
    signature = _request_path_signature(request, status_code)
    if not _should_notify_ops(status_code, signature):
        return
    _record_ops_error_alert(request.method, status_code, signature, signature, detail)
    if not OPS_ERROR_NOTIFICATIONS_ENABLED or not OPS_ALERTS_TOPIC_ARN:
        return
    if not _should_email_ops(request.method, status_code, signature):
        return
    try:
        sns_client.publish(
            TopicArn=OPS_ALERTS_TOPIC_ARN,
            Subject=f"[Moral Torture Machine] {status_code} on {signature}"[:100],
            Message=(
                f"{request.method} {signature} returned {status_code}.\n\n"
                f"Detail: {detail}\n\n"
                "This alert is coalesced: at most one email per (status code, route) "
                f"every {OPS_ERROR_NOTIFICATION_COOLDOWN_SECONDS}s per warm Lambda container."
            ),
        )
    except Exception:
        logger.exception("Failed to publish ops error notification to SNS")


@app.middleware("http")
async def notify_ops_of_errors(request: Request, call_next):
    """TASK-104: email any 4xx/5xx through SNS, including uncaught exceptions
    (which Starlette would otherwise turn into a bare 500 further up the
    stack). Registered after the burst guard so it also observes its 429s.
    ADR-045 deliberately keeps this broad (most 4xx here are expected
    business outcomes, not bugs) - `request.state.expected_business_error`
    (TASK-140) is a narrow, explicit opt-out for the rare case where a route
    already knows for certain, at the point it happens, that a given
    response is not just expected but not worth an ops alert at all (e.g.
    the TASK-136 login-required gate, which the frontend already handles
    with its own UI); it is not a general-purpose escape hatch for ordinary
    404/409/403s, which stay covered by the cooldown + later sweep."""
    try:
        response = await call_next(request)
    except Exception as exc:
        _notify_ops_of_error(request, 500, f"Unhandled exception: {exc}")
        raise
    if response.status_code >= 400 and not getattr(request.state, "expected_business_error", False):
        _notify_ops_of_error(request, response.status_code, "See CloudWatch logs for the request detail.")
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """TASK-198: FastAPI's default 422 handler (which this replicates below,
    response body included) never logs anything server-side, so the
    notify_ops_of_errors middleware's "See CloudWatch logs for the request
    detail" was misleading for validation errors - there was nothing there to
    see. Logs only which field failed (`loc`) and which constraint it failed
    (`type`), never `msg`/`input`, which can echo back the rejected value
    (potentially user-entered text) - keeping this diagnostic privacy-safe
    per the no-request-body-logging rule."""
    logger.warning(
        "Validation error on %s %s: %s",
        request.method,
        request.url.path,
        [{"loc": error.get("loc"), "type": error.get("type")} for error in exc.errors()],
    )
    return JSONResponse(
        status_code=422,
        content=jsonable_encoder({"detail": exc.errors()}),
    )

@app.get("/")
async def root():
    """Health check endpoint"""
    return {"status": "ok", "message": "Moral Torture Machine API"}

@app.get("/robots.txt", response_class=PlainTextResponse)
async def robots_txt():
    """TASK-131: this is the API domain, not the indexable frontend (which
    already serves its own robots.txt via CloudFront/S3) - scanners probing
    it directly used to get a real 404, which kept triggering ops error
    alerts for harmless bot noise. A disallow-all is both accurate (nothing
    here is meant to be crawled) and stops the noise at the source."""
    return "User-agent: *\nDisallow: /\n"

@app.get("/auth/me")
async def authenticated_profile(request: Request):
    """Return the verified caller profile without trusting client-side claims."""
    claims = require_authenticated_user(request)
    upsert_user_record(claims["sub"], claims)
    groups = claims.get("cognito:groups", [])
    if isinstance(groups, str):
        groups = [groups]
    return {
        "sub": claims["sub"],
        "email": claims.get("email"),
        "name": claims.get("name"),
        "emailVerified": bool(claims.get("email_verified", False)),
        "groups": groups,
        "isAdmin": "admins" in groups,
    }

@app.post("/users/claim-anonymous-data")
async def claim_anonymous_data(claim_request: ClaimAnonymousDataRequest, request: Request):
    """Link the caller's anonymous activity to their authenticated account.

    Repeating the claim from the same account is a safe no-op. Claiming an
    anonymous_user_id already linked to a different account is rejected with
    409 rather than silently reassigning ownership.
    """
    claims = require_authenticated_user(request)
    upsert_user_record(claims["sub"], claims)
    claim_anonymous_user_id(claims["sub"], claim_request.anonymousUserId)
    return {"claimed": True, "anonymousUserId": claim_request.anonymousUserId}


def _query_all(dynamodb_table, **query_kwargs) -> list[dict[str, Any]]:
    """Return every page of a DynamoDB query without exposing pagination to
    account export/deletion callers."""
    items = []
    while True:
        response = dynamodb_table.query(**query_kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            return items
        query_kwargs["ExclusiveStartKey"] = last_key


def _scan_all(dynamodb_table, **scan_kwargs) -> list[dict[str, Any]]:
    """Return every page of a narrowly filtered DynamoDB scan."""
    items = []
    while True:
        response = dynamodb_table.scan(**scan_kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            return items
        scan_kwargs["ExclusiveStartKey"] = last_key


def _claimed_anonymous_ids(account_sub: str) -> tuple[list[str], list[dict[str, Any]]]:
    """Use claim-lock rows as the authoritative account-to-device mapping.

    The duplicated set on the user record is useful for display, but an
    account deletion must not trust a stale value that could theoretically be
    claimed by a different account after a partial historic cleanup.

    TASK-301/ADR-137: this used to be a full-table Scan of users_table on
    every call - including GET /users/me/archetype and /users/me/duel-stats,
    routine pages a logged-in user visits often, not just the rare export/
    delete path - the same architectural bug TASK-300 fixed for the admin
    dashboard. OwnerSubIndex (hash key ownerSub) makes this a Query scoped to
    just this account's own claim-lock rows instead.
    """
    claim_locks = _query_all(
        users_table,
        IndexName="OwnerSubIndex",
        KeyConditionExpression="ownerSub = :owner",
        ExpressionAttributeValues={":owner": account_sub},
    )
    anonymous_ids = sorted({
        str(lock["sub"])[len("anon#"):]
        for lock in claim_locks
        if str(lock.get("sub", "")).startswith("anon#")
    })
    return anonymous_ids, claim_locks


def _scan_for_anonymous_ids(
    dynamodb_table,
    attribute_name: str,
    anonymous_ids: list[str],
) -> list[dict[str, Any]]:
    """Scan an unindexed anonymous-id attribute once per claimed identity.

    These domains are currently small and have bounded retention. The profile
    and product-events paths use their existing GSIs instead; adding broad new
    GSIs only for an infrequent privacy request would add persistent cost.
    """
    items = []
    for anonymous_id in anonymous_ids:
        items.extend(_scan_all(
            dynamodb_table,
            FilterExpression="#anonymous_id = :anonymous_id",
            ExpressionAttributeNames={"#anonymous_id": attribute_name},
            ExpressionAttributeValues={":anonymous_id": anonymous_id},
        ))
    return items


def _profiles_for_anonymous_ids(anonymous_ids: list[str]) -> list[dict[str, Any]]:
    profiles = []
    for anonymous_id in anonymous_ids:
        profiles.extend(_query_all(
            moral_profiles_table,
            IndexName="OwnerIndex",
            KeyConditionExpression="ownerAnonymousUserId = :owner",
            ExpressionAttributeValues={":owner": anonymous_id},
        ))
    return profiles


def _product_events_for_anonymous_ids(anonymous_ids: list[str]) -> list[dict[str, Any]]:
    events = []
    for anonymous_id in anonymous_ids:
        events.extend(_query_all(
            product_events_table,
            IndexName="AnonymousUserIndex",
            KeyConditionExpression="anonymousUserId = :owner",
            ExpressionAttributeValues={":owner": anonymous_id},
        ))
    return events


def _daily_votes_for_anonymous_ids(anonymous_ids: list[str]) -> list[dict[str, Any]]:
    """Daily participation is private account data for export/deletion. The
    aggregate row has no anonymousUserId and is deliberately not queried or
    removed here, so deletion cannot alter an already anonymous statistic."""
    votes = []
    for anonymous_id in anonymous_ids:
        votes.extend(_query_all(
            daily_moral_crime_votes_table,
            IndexName="AnonymousUserIndex",
            KeyConditionExpression="anonymousUserId = :owner",
            ExpressionAttributeValues={":owner": anonymous_id},
        ))
    return votes


def _collect_account_data(account_sub: str) -> dict[str, Any]:
    """Build one complete, repeatable data plan for export or deletion."""
    account = users_table.get_item(Key={"sub": account_sub}).get("Item", {})
    anonymous_ids, claim_locks = _claimed_anonymous_ids(account_sub)
    return {
        "account": account,
        "anonymousIds": anonymous_ids,
        "claimLocks": claim_locks,
        "profiles": _profiles_for_anonymous_ids(anonymous_ids),
        "duelParticipations": _scan_for_anonymous_ids(
            challenge_participants_table,
            "anonymousUserId",
            anonymous_ids,
        ),
        "partyParticipations": _scan_for_anonymous_ids(
            party_participants_table,
            "participantId",
            anonymous_ids,
        ),
        "productEvents": _product_events_for_anonymous_ids(anonymous_ids),
        "dailyVotes": _daily_votes_for_anonymous_ids(anonymous_ids),
        "legacyEvents": _scan_for_anonymous_ids(
            analytics_table,
            "anonymousUserId",
            anonymous_ids,
        ),
    }


def _portable_value(value: Any) -> Any:
    """Convert DynamoDB values into JSON-safe portable export values."""
    if isinstance(value, Decimal):
        return decimal_to_native(value)
    if isinstance(value, set):
        return sorted(_portable_value(item) for item in value)
    if isinstance(value, list):
        return [_portable_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _portable_value(item) for key, item in value.items()}
    return value


def _portable_profile(profile: dict[str, Any]) -> dict[str, Any]:
    result = _portable_value(profile)
    averages = result.get("dimensionAverages")
    if isinstance(averages, str):
        try:
            result["dimensionAverages"] = json.loads(averages)
        except json.JSONDecodeError:
            # Existing rows should always contain valid JSON. Preserve an
            # unexpected historic value rather than making export fail.
            pass
    return result


def _portable_duel_participation(participation: dict[str, Any]) -> dict[str, Any]:
    return _portable_value({
        key: participation[key]
        for key in ("challengeToken", "role", "profilePublicId", "joinedAt", "submittedAt")
        if key in participation
    })


def _portable_party_participation(participation: dict[str, Any]) -> dict[str, Any]:
    return _portable_value({
        key: participation[key]
        for key in ("roomCode", "displayName", "isHost", "joinedAt", "votes", "completedAt")
        if key in participation
    })


def _portable_daily_vote(vote: dict[str, Any]) -> dict[str, Any]:
    return _portable_value({
        key: vote[key]
        for key in ("dayKey", "choice", "dilemmaBaseId", "createdAt")
        if key in vote
    })


@app.get("/users/export")
async def export_user_data(request: Request):
    """Return every current data domain linked to the caller's account."""
    claims = require_authenticated_user(request)
    data = _collect_account_data(claims["sub"])
    account = data["account"]
    return {
        "schemaVersion": 3,
        "exportedAt": datetime.now(timezone.utc).isoformat(),
        "account": _portable_value({
            "sub": claims["sub"],
            "email": account.get("email"),
            "createdAt": account.get("createdAt"),
            "updatedAt": account.get("updatedAt"),
            "lastActiveAt": account.get("lastActiveAt"),
        }),
        "claimedAnonymousUserIds": data["anonymousIds"],
        "moralProfiles": [_portable_profile(profile) for profile in data["profiles"]],
        "duelParticipations": [
            _portable_duel_participation(participation)
            for participation in data["duelParticipations"]
        ],
        "partyParticipations": [
            _portable_party_participation(participation)
            for participation in data["partyParticipations"]
        ],
        "dailyParticipations": [
            _portable_daily_vote(vote)
            for vote in data["dailyVotes"]
        ],
        "analytics": {
            "productEvents": _portable_value(data["productEvents"]),
            "legacyEvents": _portable_value(data["legacyEvents"]),
        },
    }


@app.get("/users/me/archetype")
async def get_my_latest_archetype(request: Request, language: str = "en"):
    """TASK-177.2: the caller's current moral archetype, for the /account
    'My Profile' redesign (TASK-177). Reuses the OwnerIndex GSI already
    queried by /users/export, resolved across every anonymous_user_id ever
    claimed to this account (the claim-lock rows are the authoritative
    mapping, TASK-13) - not just the current device's anonymous id, so the
    result is correct even after a claim on a second device. Recomputes the
    archetype from the stored dimension averages using the current catalog,
    same non-frozen rule as every other profile read (ADR-072); never caches
    an archetype name/id from a prior read."""
    claims = require_authenticated_user(request)
    anonymous_ids, _ = _claimed_anonymous_ids(claims["sub"])
    if not anonymous_ids:
        return {"archetype": None}

    now_seconds = int(time.time())
    valid_profiles = [
        profile for profile in _profiles_for_anonymous_ids(anonymous_ids)
        if profile.get("expirationTime") is None or int(profile["expirationTime"]) > now_seconds
    ]
    if not valid_profiles:
        return {"archetype": None}

    latest_profile = max(valid_profiles, key=lambda profile: int(profile.get("createdAt", 0)))
    averages = json.loads(latest_profile["dimensionAverages"])
    return {
        "archetype": assign_archetype(averages, language=language),
        # TASK-193: the frontend passes this straight through to
        # POST /challenges so challenge creation targets the exact profile
        # shown here - create_challenge's own profilePublicId-less fallback
        # only resolves the *current device's* anonymous_user_id, which
        # this endpoint deliberately does not limit itself to (see above).
        "profilePublicId": latest_profile["publicId"],
    }


# TASK-177.4: bounded window over a claimed identity's most recent Duel
# participations - large enough to make "Duels completed"/"avg compatibility"
# accurate for any realistic player at current product scale, small enough
# to keep the per-view DynamoDB read count predictable regardless of how the
# table grows. Revisit if real usage ever approaches this per account.
_DUEL_STATS_PARTICIPATION_LIMIT = 50
_DUEL_STATS_RECENT_LIMIT = 5


def _duel_participations_for_anonymous_ids(anonymous_ids: list[str]) -> list[dict[str, Any]]:
    """Most recent participations first, via the ParticipantIndex GSI (never
    a table Scan) - submittedAt exists on every row (TASK-34/36) so it works
    as a recency key even though it does not by itself mean the challenge
    reached 'completed'; callers still check challenges_table.status."""
    participations: list[dict[str, Any]] = []
    for anonymous_id in anonymous_ids:
        response = challenge_participants_table.query(
            IndexName="ParticipantIndex",
            KeyConditionExpression="anonymousUserId = :owner",
            ExpressionAttributeValues={":owner": anonymous_id},
            ScanIndexForward=False,
            Limit=_DUEL_STATS_PARTICIPATION_LIMIT,
        )
        participations.extend(response.get("Items", []))
    participations.sort(key=lambda item: int(item.get("submittedAt", 0)), reverse=True)
    return participations[:_DUEL_STATS_PARTICIPATION_LIMIT]


def _compute_duel_stats_for_anonymous_ids(anonymous_ids: list[str], language: str) -> dict[str, Any]:
    completed_count = 0
    agreement_sum = 0.0
    distinct_archetype_ids: set[str] = set()
    recent: list[dict[str, Any]] = []
    own_averages_by_profile_id: dict[str, dict[str, float]] = {}

    for participation in _duel_participations_for_anonymous_ids(anonymous_ids):
        token = participation["challengeToken"]
        own_role = participation["role"]
        own_profile_id = participation.get("profilePublicId")
        if not own_profile_id:
            continue  # A joined-but-never-submitted invitee row has no profile yet.

        challenge = challenges_table.get_item(Key={"challengeToken": token}).get("Item")
        if not challenge or challenge.get("status") != "completed":
            continue

        opponent_role = "invitee" if own_role == "creator" else "creator"
        opponent_participant = get_participant(token, opponent_role)
        if not opponent_participant or not opponent_participant.get("profilePublicId"):
            continue

        opponent_profile = moral_profiles_table.get_item(
            Key={"publicId": opponent_participant["profilePublicId"]},
        ).get("Item")
        if not opponent_profile:
            continue  # The opponent's profile has since expired/been deleted.

        if own_profile_id not in own_averages_by_profile_id:
            own_profile = moral_profiles_table.get_item(Key={"publicId": own_profile_id}).get("Item")
            if not own_profile:
                continue
            own_averages_by_profile_id[own_profile_id] = json.loads(own_profile["dimensionAverages"])
        own_averages = own_averages_by_profile_id[own_profile_id]
        opponent_averages = json.loads(opponent_profile["dimensionAverages"])

        compatibility = compute_compatibility(own_averages, opponent_averages)
        opponent_archetype = assign_archetype(opponent_averages, language=language)
        completed_at = (
            opponent_participant["submittedAt"] if opponent_role == "invitee"
            else participation["submittedAt"]
        )

        completed_count += 1
        agreement_sum += compatibility["overallAgreementPct"]
        distinct_archetype_ids.add(opponent_archetype["archetypeId"])
        if len(recent) < _DUEL_STATS_RECENT_LIMIT:
            recent.append({
                "challengeToken": token,
                "opponentArchetype": opponent_archetype,
                "overallAgreementPct": compatibility["overallAgreementPct"],
                "completedAt": completed_at,
            })

    return {
        "completedDuelsCount": completed_count,
        "averageCompatibilityPct": round(agreement_sum / completed_count, 1) if completed_count else None,
        "distinctArchetypesMet": len(distinct_archetype_ids),
        "recentDuels": recent,
    }


@app.get("/users/me/duel-stats")
async def get_my_duel_stats(request: Request, language: str = "en"):
    """TASK-177.4: Duel track-record summary for the /account 'My Profile'
    redesign - completed count, average compatibility, distinct opponent
    archetypes met, and the most recent completed Duels with enough detail
    to link back to their comparison or start a rematch. Requires the
    ParticipantIndex GSI on challenge_participants (added alongside this
    endpoint); compatibility/opponent archetype are always recomputed from
    stored dimension averages, never cached, for the same reason profile
    reads never freeze an archetype (ADR-072)."""
    claims = require_authenticated_user(request)
    anonymous_ids, _ = _claimed_anonymous_ids(claims["sub"])
    if not anonymous_ids:
        return {
            "completedDuelsCount": 0,
            "averageCompatibilityPct": None,
            "distinctArchetypesMet": 0,
            "recentDuels": [],
        }
    return _compute_duel_stats_for_anonymous_ids(anonymous_ids, language)


def _delete_records(dynamodb_table, keys: list[dict[str, Any]]) -> int:
    deleted = 0
    seen = set()
    for key in keys:
        marker = tuple(sorted(key.items()))
        if marker in seen:
            continue
        seen.add(marker)
        dynamodb_table.delete_item(Key=key)
        deleted += 1
    return deleted


def _remove_rematch_references(deleted_tokens: set[str]) -> None:
    for token in deleted_tokens:
        for challenge in _scan_all(
            challenges_table,
            FilterExpression="rematchOfToken = :token",
            ExpressionAttributeValues={":token": token},
        ):
            challenges_table.update_item(
                Key={"challengeToken": challenge["challengeToken"]},
                UpdateExpression="REMOVE rematchOfToken",
            )


def _delete_duel_data(participations: list[dict[str, Any]]) -> int:
    tokens = {str(item["challengeToken"]) for item in participations if item.get("challengeToken")}
    for token in tokens:
        all_participants = _query_all(
            challenge_participants_table,
            KeyConditionExpression="challengeToken = :token",
            ExpressionAttributeValues={":token": token},
        )
        _delete_records(
            challenge_participants_table,
            [
                {"challengeToken": item["challengeToken"], "role": item["role"]}
                for item in all_participants
            ] + [
                # TASK-391: the guest's result kept under the group's link.
                {"challengeToken": item["groupToken"], "role": f"{GROUP_DUEL_RESULT_ROLE_PREFIX}{token}"}
                for item in all_participants if item.get("groupToken")
            ],
        )
        challenges_table.delete_item(Key={"challengeToken": token})
    _remove_rematch_references(tokens)
    return len(tokens)


def _delete_party_data(participations: list[dict[str, Any]]) -> int:
    """Removes every participant's data exactly as before (ADR-073: a Party
    Room with the deleted participant's derived data - votes, awards, group
    verdict - still in it would keep an incoherent comparison alive for the
    others). TASK-199: the room row itself is replaced with a minimal
    tombstone rather than hard-deleted, so a still-open, still-polling
    co-participant's client gets a distinct "a participant left" 410 instead
    of an unexplained 404 - the tombstone carries no participant data,
    votes, or derived content, so it changes nothing about what ADR-073
    actually removes."""
    room_codes = {str(item["roomCode"]) for item in participations if item.get("roomCode")}
    for room_code in room_codes:
        all_participants = _query_all(
            party_participants_table,
            KeyConditionExpression="roomCode = :room",
            ExpressionAttributeValues={":room": room_code},
        )
        _delete_records(
            party_participants_table,
            [
                {"roomCode": item["roomCode"], "participantId": item["participantId"]}
                for item in all_participants
            ],
        )
        party_rooms_table.put_item(Item={
            "roomCode": room_code,
            "status": "participant_left",
            "expirationTime": int(time.time()) + PARTY_ROOM_TOMBSTONE_TTL_SECONDS,
        })
    return len(room_codes)


def _delete_linked_account_data(data: dict[str, Any]) -> dict[str, int]:
    """Delete raw user-linked domains while preserving only aggregates.

    This deliberately removes an entire shared Duel/Party object when the
    caller contributed to it: derived scores, archetypes and pair insights
    would otherwise still retain information about the deleted participant.
    """
    _delete_profile_og_html([profile["publicId"] for profile in data["profiles"]])
    counts = {
        "moralProfiles": _delete_records(
            moral_profiles_table,
            [{"publicId": profile["publicId"]} for profile in data["profiles"]],
        ),
        "challenges": _delete_duel_data(data["duelParticipations"]),
        "partyRooms": _delete_party_data(data["partyParticipations"]),
        "dailyVotes": _delete_records(
            daily_moral_crime_votes_table,
            [
                {"dayKey": vote["dayKey"], "entryKey": vote["entryKey"]}
                for vote in data["dailyVotes"]
            ],
        ),
        "productEvents": _delete_records(
            product_events_table,
            [{"eventId": item["eventId"]} for item in data["productEvents"]],
        ),
        "legacyEvents": _delete_records(
            analytics_table,
            [
                {"sessionId": item["sessionId"], "timestamp": item["timestamp"]}
                for item in data["legacyEvents"]
            ],
        ),
    }
    _analytics_overview_cache.clear()
    return counts


def _resolve_cognito_username(cognito_username: str | None, account_sub: str) -> str | None:
    """Find a legacy federated username only when it was never persisted.

    New account records retain ``cognito:username``. Historic rows may
    predate that field and a Cognito federated username is not safely inferred
    from an email address, so the retention job looks up the immutable sub.
    """
    if cognito_username or not COGNITO_USER_POOL_ID:
        return cognito_username
    safe_sub = account_sub.replace('"', '')
    try:
        response = cognito_idp_client.list_users(
            UserPoolId=COGNITO_USER_POOL_ID,
            Filter=f'sub = "{safe_sub}"',
            Limit=1,
        )
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code")
        logger.warning("Unable to find Cognito user for retention: %s", code or type(error).__name__)
        raise HTTPException(status_code=503, detail="Account identity lookup unavailable")
    users = response.get("Users", [])
    return users[0].get("Username") if users else None


def _delete_cognito_user(cognito_username: str | None, account_sub: str) -> None:
    if not COGNITO_USER_POOL_ID:
        # Unit tests intentionally run without an external Cognito pool.
        return
    cognito_username = _resolve_cognito_username(cognito_username, account_sub)
    if not cognito_username:
        # A retention retry can reach a row whose Cognito identity has already
        # been removed by a prior partial request. Treat that as success.
        return
    try:
        cognito_idp_client.admin_delete_user(
            UserPoolId=COGNITO_USER_POOL_ID,
            Username=cognito_username,
        )
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code")
        if code != "UserNotFoundException":
            logger.warning("Unable to delete Cognito user: %s", code or type(error).__name__)
            raise HTTPException(status_code=503, detail="Account deletion service unavailable")


def _delete_account_by_sub(account_sub: str, cognito_username: str | None) -> dict[str, int]:
    """Idempotently cascade app data first, then remove the sign-in identity."""
    data = _collect_account_data(account_sub)
    counts = _delete_linked_account_data(data)
    _delete_cognito_user(cognito_username, account_sub)
    _delete_records(
        users_table,
        [{"sub": lock["sub"]} for lock in data["claimLocks"]],
    )
    users_table.delete_item(Key={"sub": account_sub})
    return counts


def _retention_expiration_from_activity(item: dict[str, Any], retention_seconds: int) -> int:
    """Derive a seconds-based expiry from the millisecond activity fields."""
    for field in ("lastActiveAt", "lastAccessedAt", "updatedAt", "createdAt"):
        value = item.get(field)
        if value is None:
            continue
        try:
            return int(int(value) / 1000) + retention_seconds
        except (TypeError, ValueError):
            continue
    return int(time.time()) + retention_seconds


def _sweep_expired_profiles(now_seconds: int) -> int:
    deleted = 0
    for profile in _scan_all(moral_profiles_table):
        expiration_time = profile.get("expirationTime")
        if expiration_time is None:
            expiration_time = _retention_expiration_from_activity(profile, PROFILE_RETENTION_SECONDS)
            moral_profiles_table.update_item(
                Key={"publicId": profile["publicId"]},
                UpdateExpression="SET expirationTime = :expiration_time",
                ExpressionAttributeValues={":expiration_time": expiration_time},
            )
        if int(expiration_time) <= now_seconds:
            _delete_profile_og_html([profile["publicId"]])
            moral_profiles_table.delete_item(Key={"publicId": profile["publicId"]})
            deleted += 1
    return deleted


def _sweep_expired_accounts(now_seconds: int) -> int:
    deleted = 0
    for account in _scan_all(users_table):
        # Claim-lock rows are handled by their owning account's cascade.
        if not account.get("createdAt") or str(account.get("sub", "")).startswith("anon#"):
            continue
        expiration_time = account.get("expirationTime")
        if expiration_time is None:
            expiration_time = _retention_expiration_from_activity(account, ACCOUNT_RETENTION_SECONDS)
            users_table.update_item(
                Key={"sub": account["sub"]},
                UpdateExpression="SET expirationTime = :expiration_time",
                ExpressionAttributeValues={":expiration_time": expiration_time},
            )
        if int(expiration_time) > now_seconds:
            continue
        try:
            _delete_account_by_sub(
                account["sub"],
                account.get("cognitoUsername"),
            )
            deleted += 1
        except Exception:
            # Preserve the account/claim locks when Cognito is temporarily
            # unavailable. The next daily run retries the idempotent cascade.
            logger.exception("Retention sweep failed for expired account")
    return deleted


def retention_sweep_handler(_event, _context):
    """Daily retention job for twelve-month profiles and authenticated users.

    DynamoDB TTL alone cannot delete a Cognito identity or cascade through
    shared Duel/Party records, so EventBridge invokes this handler once per
    day. Short-lived raw analytics and social-session tables keep their own
    native TTLs.
    """
    now_seconds = int(time.time())
    deleted_profiles = _sweep_expired_profiles(now_seconds)
    deleted_accounts = _sweep_expired_accounts(now_seconds)
    _analytics_overview_cache.clear()
    result = {
        "deletedProfiles": deleted_profiles,
        "deletedAccounts": deleted_accounts,
    }
    logger.info("Retention sweep completed: %s", result)
    return result


@app.delete("/users/me")
async def delete_user_account(request: Request):
    """Delete the caller's account, linked app data, and Cognito identity."""
    claims = require_authenticated_user(request)
    counts = _delete_account_by_sub(claims["sub"], claims.get("cognito:username"))
    return {"deleted": True, "deletedData": counts}

def _track_duel_event(
    request: Request | None,
    action_type: str,
    action_data: dict[str, Any] | None = None,
    recipient_anonymous_user_id: str | None = None,
    recipient_platform: str | None = None,
) -> None:
    """`recipient_*` is for an event that belongs to someone other than the
    caller (TASK-275: a push delivered to the Duel creator while the invitee's
    request is the one running). The caller's install/version/timezone are
    dropped then, so they are not attributed to the recipient."""
    context = extract_client_analytics_context(request) if request is not None else {
        "anonymous_user_id": None, "install_id": None, "platform": None,
        "app_version": None, "client_language": None, "time_zone": None,
    }
    if recipient_anonymous_user_id:
        context = {
            "anonymous_user_id": recipient_anonymous_user_id,
            "install_id": None,
            "platform": recipient_platform,
            "app_version": None,
            "client_language": None,
            "time_zone": None,
        }
    # No request means a scheduled job (the Daily push): "unknown" is the
    # session id the activity measures already ignore.
    track_analytics_event(
        session_id=extract_session_id(request) if request is not None else "unknown",
        action_type=action_type,
        action_data=action_data or {},
        user_agent=request.headers.get("User-Agent") if request is not None else None,
        ip_address=(request.client.host if request.client else None) if request is not None else None,
        **context,
    )

@app.post("/profiles")
async def create_profile(profile_request: CreateProfileRequest, request: Request):
    """Create a persistent, shareable moral profile (TASK-28).

    Reuses the same deterministic archetype computation as /analyze-results;
    this never depends on Groq. Anonymous-first: only the existing
    X-Anonymous-User-Id identity is required, matching every other endpoint.
    """
    anonymous_user_id = require_anonymous_user_id(request)
    result = create_moral_profile(anonymous_user_id, profile_request.answers, profile_request.language)
    _track_duel_event(request, "profile_created", {
        "archetype_id": result["archetypeId"],
        "archetypes_version": result["archetypesVersion"],
    })
    return result

@app.get("/profiles/{public_id}")
async def get_profile(public_id: str, request: Request, language: str = "en"):
    """Public, unlisted profile read (TASK-28/29). Excludes the owning
    anonymous_user_id and any other private attribute; publicId is a random,
    non-enumerable token so this is not a listing."""
    item = get_profile_or_404(public_id)
    averages = json.loads(item["dimensionAverages"])
    archetype = assign_archetype(averages, language=language)
    return {
        "publicId": public_id,
        "averages": averages,
        "createdAt": item["createdAt"],
        **archetype,
    }

@app.get("/dilemmas/by-ids")
async def get_dilemmas_by_ids(ids: str, request: Request, language: str = "en"):
    """Fetch specific dilemmas by their language-neutral baseId, in order.

    Used to serve a Duel invitee the exact same dilemmas the creator
    answered, in the invitee's own language (dilemmas share one baseId
    across languages; see scripts/populate_dynamodb_multilang.py).
    """
    if not language or len(language) > 10 or not language.isalpha():
        raise HTTPException(status_code=400, detail="Invalid language parameter")
    base_ids = [item.strip() for item in ids.split(",") if item.strip()][:20]
    if not base_ids:
        raise HTTPException(status_code=400, detail="No dilemma ids provided")

    keys = [{"_id": f"{base_id}-{language}"} for base_id in base_ids]
    response = dynamodb.batch_get_item(RequestItems={DYNAMODB_TABLE: {"Keys": keys}})
    items_by_key = {
        item["_id"]: decimal_to_native(item)
        for item in response.get("Responses", {}).get(DYNAMODB_TABLE, [])
    }
    ordered = [
        items_by_key[f"{base_id}-{language}"]
        for base_id in base_ids
        if f"{base_id}-{language}" in items_by_key
    ]
    return {"dilemmas": ordered}


def _load_gamebook_chapters() -> dict[str, dict[str, Any]]:
    """Load the physical gamebook's chapter -> dilemma mapping (TASK-291).

    backend/data/gamebook_chapters.json is a generated file - the real,
    hand-edited source of truth is book/chapters/registry.json, and
    book/qr/generate_qr.py regenerates this file from it on every run (see
    that script's sync_gamebook_chapters). It's committed here, not
    gitignored, because book/'s own Typst pipeline is deliberately not part
    of any deployment (see book/README.md) and this is what the deployed
    backend actually reads at runtime - don't hand-edit it directly."""
    global _gamebook_chapters_cache
    if _gamebook_chapters_cache is not None:
        return _gamebook_chapters_cache

    candidates = (
        Path(__file__).with_name("gamebook_chapters.json"),
        Path(__file__).resolve().parent.parent / "data" / "gamebook_chapters.json",
    )
    chapters_path = next((path for path in candidates if path.exists()), None)
    if chapters_path is None:
        raise RuntimeError("Gamebook chapter catalog is unavailable")

    with chapters_path.open(encoding="utf-8") as chapters_file:
        raw_chapters = json.load(chapters_file)

    for key, chapter in raw_chapters.items():
        base_ids = chapter.get("dilemmaBaseIds")
        if (
            not isinstance(base_ids, list)
            or not (PARTY_ROOM_MIN_DILEMMAS <= len(base_ids) <= PARTY_ROOM_MAX_DILEMMAS)
            or any(not isinstance(base_id, str) or not base_id for base_id in base_ids)
            or not chapter.get("soloSlug")
            or not chapter.get("partySlug")
        ):
            raise RuntimeError(f"Gamebook chapter catalog entry '{key}' is invalid")

    _gamebook_chapters_cache = raw_chapters
    return _gamebook_chapters_cache


def _resolve_gamebook_slug(slug: str) -> tuple[str, str, list[str]] | None:
    """Resolve a printed QR slug (e.g. 'c1-solo') to its chapter key, mode
    ('solo' or 'party'), and fixed ordered dilemma base ids - or None if the
    slug matches no known chapter."""
    for chapter_key, chapter in _load_gamebook_chapters().items():
        if slug == chapter["soloSlug"]:
            return chapter_key, "solo", chapter["dilemmaBaseIds"]
        if slug == chapter["partySlug"]:
            return chapter_key, "party", chapter["dilemmaBaseIds"]
    return None


@app.get("/book/chapters/{slug}")
async def get_gamebook_chapter(slug: str, request: Request):
    """Resolve a printed gamebook QR slug to a session mode and its fixed,
    ordered dilemma set (TASK-291). Solo: the frontend fetches the actual
    dilemma content itself via the existing /dilemmas/by-ids, exactly like a
    Duel invitee is served the creator's set. Party: the frontend then calls
    POST /party-rooms with this same slug as chapterSlug, which re-resolves
    it server-side rather than trusting a client-supplied id list, so the
    two QR codes of one chapter can never diverge from each other."""
    resolved = _resolve_gamebook_slug(slug)
    if resolved is None:
        raise HTTPException(status_code=404, detail="Unknown gamebook chapter")
    chapter_key, mode, dilemma_base_ids = resolved
    _track_duel_event(request, "book_chapter_opened", {"chapter_key": chapter_key, "mode": mode})
    return {"chapterKey": chapter_key, "mode": mode, "dilemmaBaseIds": dilemma_base_ids}


def _load_daily_moral_crime_catalog() -> dict[str, Any]:
    """Load the immutable v1 Daily deck from the repository/deployment
    package. The deck is a versioned selection of the existing EN catalog,
    not a second source of dilemma copy and not AI-generated content."""
    global _daily_moral_crime_catalog_cache
    if _daily_moral_crime_catalog_cache is not None:
        return _daily_moral_crime_catalog_cache

    candidates = (
        Path(__file__).with_name("daily_moral_crime_v1.json"),
        Path(__file__).resolve().parent.parent / "data" / "daily_moral_crime_v1.json",
    )
    catalog_path = next((path for path in candidates if path.exists()), None)
    if catalog_path is None:
        raise RuntimeError("Daily Moral Crime catalog is unavailable")

    with catalog_path.open(encoding="utf-8") as catalog_file:
        raw_catalog = json.load(catalog_file)

    base_ids = raw_catalog.get("baseIds")
    if (
        not isinstance(base_ids, list)
        or not base_ids
        or len(base_ids) != len(set(base_ids))
        or any(not isinstance(base_id, str) or not base_id for base_id in base_ids)
    ):
        raise RuntimeError("Daily Moral Crime catalog has invalid baseIds")
    if raw_catalog.get("releaseHourUtc") != DAILY_MORAL_CRIME_RELEASE_HOUR_UTC:
        raise RuntimeError("Daily Moral Crime catalog has an unsupported release hour")

    try:
        start_date = datetime.strptime(raw_catalog["startDate"], "%Y-%m-%d").date()
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError("Daily Moral Crime catalog has an invalid start date") from error

    _daily_moral_crime_catalog_cache = {
        "version": str(raw_catalog.get("version") or "daily-moral-crime-v1"),
        "startDate": start_date,
        "baseIds": tuple(base_ids),
    }
    return _daily_moral_crime_catalog_cache


def _daily_moral_crime_window(now: datetime | None = None) -> dict[str, Any]:
    """Return the authoritative global Daily window.

    Every player shares a single UTC-based Daily. It rolls at 09:00 UTC,
    instead of at the device's local midnight, so the same share link always
    opens the same question across time zones. The frontend only formats the
    returned next release timestamp in the device's local time.
    """
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)
    release_at = now.replace(
        hour=DAILY_MORAL_CRIME_RELEASE_HOUR_UTC,
        minute=0,
        second=0,
        microsecond=0,
    )
    if now < release_at:
        release_at -= timedelta(days=1)
    return {
        "dayKey": release_at.date().isoformat(),
        "releaseAt": release_at,
        "nextReleaseAt": release_at + timedelta(days=1),
    }


def _daily_moral_crime_base_id(day_key: str) -> tuple[str, str]:
    catalog = _load_daily_moral_crime_catalog()
    try:
        day = datetime.strptime(day_key, "%Y-%m-%d").date()
    except ValueError as error:
        raise RuntimeError("Daily Moral Crime day key is invalid") from error
    index = (day - catalog["startDate"]).days % len(catalog["baseIds"])
    return catalog["baseIds"][index], catalog["version"]


def _daily_moral_crime_dilemma(day_key: str) -> tuple[dict[str, Any], str]:
    base_id, catalog_version = _daily_moral_crime_base_id(day_key)
    dilemma = decimal_to_native(table.get_item(Key={"_id": f"{base_id}-en"}).get("Item") or {})
    if not dilemma:
        logger.error("Daily Moral Crime configured dilemma is missing: %s", base_id)
        raise HTTPException(status_code=503, detail="Today's dilemma is temporarily unavailable")
    return dilemma, catalog_version


def _daily_moral_crime_participant_key(anonymous_user_id: str) -> str:
    return f"{DAILY_MORAL_CRIME_PARTICIPANT_PREFIX}{anonymous_user_id}"


def _daily_moral_crime_vote(day_key: str, anonymous_user_id: str) -> dict[str, Any] | None:
    return daily_moral_crime_votes_table.get_item(Key={
        "dayKey": day_key,
        "entryKey": _daily_moral_crime_participant_key(anonymous_user_id),
    }).get("Item")


def _daily_moral_crime_results(day_key: str) -> dict[str, int]:
    aggregate = daily_moral_crime_votes_table.get_item(Key={
        "dayKey": day_key,
        "entryKey": DAILY_MORAL_CRIME_AGGREGATE_KEY,
    }).get("Item") or {}
    first_votes = int(aggregate.get("firstVotes", 0))
    second_votes = int(aggregate.get("secondVotes", 0))
    total_votes = first_votes + second_votes
    return {
        "firstVotes": first_votes,
        "secondVotes": second_votes,
        "totalVotes": total_votes,
        "firstPct": round((first_votes / total_votes) * 100) if total_votes else 0,
        "secondPct": round((second_votes / total_votes) * 100) if total_votes else 0,
    }


def _daily_moral_crime_response(
    window: dict[str, Any],
    anonymous_user_id: str,
) -> dict[str, Any]:
    dilemma, catalog_version = _daily_moral_crime_dilemma(window["dayKey"])
    vote = _daily_moral_crime_vote(window["dayKey"], anonymous_user_id)
    response = {
        "dayKey": window["dayKey"],
        "catalogVersion": catalog_version,
        "releaseAt": window["releaseAt"].isoformat(),
        "nextReleaseAt": window["nextReleaseAt"].isoformat(),
        "dilemma": {
            "baseId": dilemma.get("baseId") or dilemma.get("_id", "").removesuffix("-en"),
            "dilemma": dilemma.get("dilemma"),
            "firstAnswer": dilemma.get("firstAnswer"),
            "secondAnswer": dilemma.get("secondAnswer"),
        },
        "hasVoted": vote is not None,
    }
    # Aggregates and the tailored reflection stay behind the vote. The raw
    # anonymous identity and every other participant's individual answer are
    # never included in this response.
    if vote:
        choice = str(vote["choice"])
        response["choice"] = choice
        response["reflection"] = dilemma.get(
            "teaseOption1" if choice == "first" else "teaseOption2",
            "",
        )
        response["results"] = _daily_moral_crime_results(window["dayKey"])
    return response


def _dynamodb_item(values: dict[str, Any]) -> dict[str, Any]:
    return {key: _dynamodb_type_serializer.serialize(value) for key, value in values.items()}


@app.get("/daily-moral-crime")
async def get_daily_moral_crime(request: Request):
    """Serve today's global Daily without leaking aggregate results before
    the caller has cast their one anonymous vote."""
    anonymous_user_id = require_anonymous_user_id(request)
    return _daily_moral_crime_response(_daily_moral_crime_window(), anonymous_user_id)


@app.post("/daily-moral-crime/vote")
async def vote_daily_moral_crime(vote_request: DailyMoralCrimeVoteRequest, request: Request):
    """Atomically store one immutable Daily vote and increment its aggregate.

    A DynamoDB transaction means a retry cannot double-count: the personal
    row and the aggregate counter either both change or neither changes.
    Repeating the same request returns the original choice as a successful
    idempotent read, rather than forcing the UI into an error state.
    """
    anonymous_user_id = require_anonymous_user_id(request)
    window = _daily_moral_crime_window()
    if vote_request.dayKey != window["dayKey"]:
        # Do not let a tab kept open across the 09:00 UTC rollover apply a
        # choice made for yesterday's text to today's entirely different one.
        request.state.expected_business_error = True
        raise HTTPException(status_code=409, detail="daily_changed")
    dilemma, _ = _daily_moral_crime_dilemma(window["dayKey"])
    choice = vote_request.choice
    now_ms = int(time.time() * 1000)
    expires_at = int(time.time()) + DAILY_MORAL_CRIME_RETENTION_SECONDS
    aggregate_field = "firstVotes" if choice == "first" else "secondVotes"
    entry_key = _daily_moral_crime_participant_key(anonymous_user_id)

    try:
        dynamodb_client.transact_write_items(TransactItems=[
            {
                "Put": {
                    "TableName": DAILY_MORAL_CRIME_VOTES_TABLE,
                    "Item": _dynamodb_item({
                        "dayKey": window["dayKey"],
                        "entryKey": entry_key,
                        "anonymousUserId": anonymous_user_id,
                        "choice": choice,
                        "dilemmaBaseId": dilemma.get("baseId") or dilemma["_id"].removesuffix("-en"),
                        "createdAt": now_ms,
                        "expirationTime": expires_at,
                    }),
                    "ConditionExpression": "attribute_not_exists(dayKey) AND attribute_not_exists(entryKey)",
                },
            },
            {
                "Update": {
                    "TableName": DAILY_MORAL_CRIME_VOTES_TABLE,
                    "Key": _dynamodb_item({
                        "dayKey": window["dayKey"],
                        "entryKey": DAILY_MORAL_CRIME_AGGREGATE_KEY,
                    }),
                    "UpdateExpression": "SET dilemmaBaseId = :base_id, updatedAt = :now, expirationTime = :expires ADD #votes :increment",
                    "ExpressionAttributeNames": {"#votes": aggregate_field},
                    "ExpressionAttributeValues": _dynamodb_item({
                        ":base_id": dilemma.get("baseId") or dilemma["_id"].removesuffix("-en"),
                        ":now": now_ms,
                        ":expires": expires_at,
                        ":increment": 1,
                    }),
                },
            },
        ])
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "TransactionCanceledException":
            # The only expected cancellation is a repeated vote. Read the
            # authoritative original answer; never let a caller replace it.
            if _daily_moral_crime_vote(window["dayKey"], anonymous_user_id):
                return _daily_moral_crime_response(window, anonymous_user_id)
        logger.warning(
            "Daily Moral Crime vote transaction failed: %s: %s | cancellation_reasons=%s",
            error.response.get("Error", {}).get("Code"),
            error.response.get("Error", {}).get("Message"),
            error.response.get("CancellationReasons"),
        )
        raise HTTPException(status_code=503, detail="Daily vote recording is temporarily unavailable")

    # TASK-375: someone who votes is engaged with the Daily whether or not
    # they tapped a notification, so do not let auto-silence count them out.
    try:
        _reset_push_unopened(anonymous_user_id, "daily")
    except Exception:
        logger.exception("Could not reset the Daily push counter")

    return _daily_moral_crime_response(window, anonymous_user_id)

@app.post("/challenges")
async def create_challenge(challenge_request: CreateChallengeRequest, request: Request):
    """Create a Moral Duel challenge from the caller's moral profile (TASK-34/35)."""
    anonymous_user_id = require_anonymous_user_id(request)

    if challenge_request.profilePublicId:
        profile = get_profile_or_404(challenge_request.profilePublicId)
        owner = profile.get("ownerAnonymousUserId")
        owned_by_caller = owner == anonymous_user_id
        if not owned_by_caller:
            # TASK-212/193: an authenticated caller's latest profile can live
            # on a different, earlier-claimed device than the one they are
            # using right now - exactly the scenario get_my_latest_archetype
            # already resolves across every claimed anonymous_user_id
            # (_claimed_anonymous_ids) before handing back this same
            # profilePublicId. Only fall back to that broader, authoritative
            # ownership check for an authenticated caller; an anonymous
            # caller has no claimed-identity set to check against, so the
            # original single-device comparison is already the correct,
            # narrowest check for them.
            claims = get_optional_user(request)
            if claims:
                claimed_ids, _ = _claimed_anonymous_ids(claims["sub"])
                owned_by_caller = owner in claimed_ids
        if not owned_by_caller:
            raise HTTPException(status_code=404, detail="Profile not found")
    else:
        profile = get_latest_profile_for_anonymous_user(anonymous_user_id)
        if not profile:
            raise HTTPException(status_code=400, detail="Complete a moral profile before creating a challenge")

    require_authenticated_for_repeat_duel(request, anonymous_user_id, exclude_public_id=profile["publicId"])

    token = generate_public_token()
    now = int(time.time() * 1000)
    expires_at = int(time.time()) + CHALLENGE_TTL_SECONDS
    challenges_table.put_item(Item={
        "challengeToken": token,
        "creatorProfileId": profile["publicId"],
        "dilemmaBaseIds": profile["dilemmaBaseIds"],
        "language": profile["language"],
        "status": "open",
        "createdAt": now,
        "expirationTime": expires_at,
    })
    challenge_participants_table.put_item(Item={
        "challengeToken": token,
        "role": "creator",
        "anonymousUserId": anonymous_user_id,
        "profilePublicId": profile["publicId"],
        "submittedAt": now,
        "expirationTime": expires_at,
    })
    _track_duel_event(request, "challenge_created", {"dilemma_count": len(profile["dilemmaBaseIds"])})
    return {"challengeToken": token, "status": "open", "dilemmaCount": len(profile["dilemmaBaseIds"])}

@app.get("/challenges/{token}")
async def open_challenge(token: str, request: Request, language: str = "en"):
    """Open a challenge link (TASK-35/38): a teaser only, never the creator's
    private answers or dimension averages before the invitee unlocks it
    (TASK-34 AC3)."""
    anonymous_user_id = require_anonymous_user_id(request)
    challenge = get_challenge_or_404(token)
    ensure_challenge_is_actionable(challenge)

    creator_participant = get_participant(token, "creator")
    creator_profile = get_profile_or_404(creator_participant["profilePublicId"])
    creator_averages = json.loads(creator_profile["dimensionAverages"])
    creator_archetype = assign_archetype(creator_averages, language=language)

    invitee_participant = get_participant(token, "invitee")
    is_own_challenge = creator_participant["anonymousUserId"] == anonymous_user_id
    is_invitee = bool(invitee_participant) and invitee_participant["anonymousUserId"] == anonymous_user_id

    # TASK-391: a link somebody else already took is still playable. `status`
    # keeps describing the challenge behind the link, because the Android app
    # up to 1.14.0 redirects on it; the two new fields are additive.
    can_join = not is_own_challenge and challenge["status"] != "completed"
    your_challenge_token = None
    if invitee_participant and not is_own_challenge and not is_invitee:
        root = _group_duel_root(challenge)
        own = _find_own_group_duel(root, anonymous_user_id) if root else None
        your_challenge_token = own["challengeToken"] if own else None
        can_join = not own and _group_duel_is_joinable(root)

    _track_duel_event(request, "challenge_opened", {"status": challenge["status"]})
    return {
        "challengeToken": token,
        "status": challenge["status"],
        "dilemmaCount": len(challenge["dilemmaBaseIds"]),
        "language": challenge["language"],
        "creatorArchetype": {
            "name": creator_archetype["name"],
            "visual": creator_archetype["visual"],
            "sharePhrase": creator_archetype["sharePhrase"],
        },
        "alreadyJoined": bool(invitee_participant),
        "isOwnChallenge": is_own_challenge,
        "canJoin": can_join,
        "yourChallengeToken": your_challenge_token,
    }

@app.post("/challenges/{token}/join")
async def join_challenge(token: str, request: Request, group: bool = False):
    """Invitee joins a challenge (TASK-35/36): idempotent for the same
    identity. A second distinct guest gets their own sibling challenge
    (TASK-391) when the client sends `group=true`, meaning it will carry on
    with the `challengeToken` returned here; without it (the Android app up
    to 1.14.0, which keeps using the link's token) they are still rejected
    up front instead of failing after answering everything."""
    anonymous_user_id = require_anonymous_user_id(request)
    challenge = get_challenge_or_404(token)
    ensure_challenge_is_actionable(challenge)

    creator_participant = get_participant(token, "creator")
    if creator_participant and creator_participant["anonymousUserId"] == anonymous_user_id:
        raise HTTPException(status_code=400, detail="You cannot join your own challenge")

    require_authenticated_for_repeat_duel(request, anonymous_user_id)

    now = int(time.time() * 1000)
    # None when the first guest is only resuming, so each position on the
    # link is counted once.
    guest_number = 1 if challenge["status"] == "open" else None
    try:
        challenge_participants_table.put_item(
            Item={
                "challengeToken": token,
                "role": "invitee",
                "anonymousUserId": anonymous_user_id,
                "joinedAt": now,
                "expirationTime": challenge.get("expirationTime"),
            },
            # Never over a submitted row: that would drop the profile the
            # finished comparison is read from.
            ConditionExpression=(
                "attribute_not_exists(challengeToken) "
                "OR (anonymousUserId = :who AND attribute_not_exists(submittedAt))"
            ),
            ExpressionAttributeValues={":who": anonymous_user_id},
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
            raise
        if not group:
            raise HTTPException(status_code=409, detail="This challenge already has a different invitee")
        challenge = _join_group_duel(request, challenge, creator_participant, anonymous_user_id)
        token = challenge["challengeToken"]
        # Absent when the guest is only resuming a sibling they already had.
        guest_number = challenge.get("guestNumber")

    if challenge["status"] == "open":
        try:
            challenges_table.update_item(
                Key={"challengeToken": token},
                UpdateExpression="SET #status = :joined",
                ConditionExpression="#status = :open",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={":joined": "joined", ":open": "open"},
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise  # Someone else already advanced the status; joining is still valid.

    _track_duel_event(request, "challenge_joined", {"guest_number": guest_number} if guest_number else None)
    return {
        "challengeToken": token,
        "dilemmaBaseIds": challenge["dilemmaBaseIds"],
        "language": challenge["language"],
        "guestNumber": guest_number,
    }

DUEL_COMPLETED_PUSH_COPY = {
    "en": ("Your Moral Duel is ready", "Someone just finished your challenge. See how you compare."),
    "it": ("Il tuo Moral Duel è pronto", "Qualcuno ha appena completato la tua sfida. Scopri come vi confrontate."),
}


def _notify_duel_creator_completed(
    request: Request, token: str, language: str, invitee_anonymous_user_id: str,
) -> None:
    """TASK-275's one push trigger: tell the Duel creator their invitee just
    finished, since the creator always answers first and is long gone by then.
    Best-effort by design - the invitee's submit has already succeeded and
    must never fail, or wait on a retry, because of a notification. Does
    nothing for a creator who never opted in (one cheap Query)."""
    try:
        creator = get_participant(token, "creator")
        creator_id = creator.get("anonymousUserId") if creator else None
        if not creator_id or creator_id == invitee_anonymous_user_id:
            return
        title, body = DUEL_COMPLETED_PUSH_COPY.get(language, DUEL_COMPLETED_PUSH_COPY["en"])
        send_push_notification(
            request, creator_id, title, body,
            {
                "url": f"/challenge/{token}/compare?utm_source=push&utm_medium=notification&utm_campaign=duel_completed",
                "tag": f"duel-{token[:12]}",
            },
            trigger="duel_completed",
        )
    except Exception:
        logger.exception("Could not send the Duel-completed push")


@app.post("/challenges/{token}/submit")
async def submit_challenge(token: str, submit_request: SubmitChallengeRequest, request: Request):
    """Invitee submits their answers (TASK-35/36): completes the challenge and
    creates the invitee's own persistent profile too, so both participants
    receive an archetype from the same loop. Immutable once submitted."""
    anonymous_user_id = require_anonymous_user_id(request)
    challenge = get_challenge_or_404(token)
    ensure_challenge_is_actionable(challenge)
    if challenge["status"] == "completed":
        raise HTTPException(status_code=409, detail="This challenge is already completed")

    invitee_participant = get_participant(token, "invitee")
    if not invitee_participant or invitee_participant["anonymousUserId"] != anonymous_user_id:
        raise HTTPException(status_code=403, detail="Join this challenge before submitting")

    profile_result = create_moral_profile(anonymous_user_id, submit_request.answers, challenge["language"])
    now = int(time.time() * 1000)
    try:
        challenge_participants_table.update_item(
            Key={"challengeToken": token, "role": "invitee"},
            UpdateExpression="SET submittedAt = :now, profilePublicId = :pid",
            ConditionExpression="attribute_not_exists(submittedAt)",
            ExpressionAttributeValues={":now": now, ":pid": profile_result["publicId"]},
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            raise HTTPException(status_code=409, detail="You already submitted your answers")
        raise

    challenges_table.update_item(
        Key={"challengeToken": token},
        UpdateExpression="SET #status = :completed",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={":completed": "completed"},
    )
    _record_group_duel_result(challenge, profile_result["averages"])
    _track_duel_event(request, "challenge_completed", {"archetype_id": profile_result["archetypeId"]})
    _notify_duel_creator_completed(request, token, challenge["language"], anonymous_user_id)
    return {"challengeToken": token, "status": "completed", "profilePublicId": profile_result["publicId"]}

def _fallback_duel_pair_insight(creator_name: str, invitee_name: str, overall_pct: int, language: str) -> str:
    """Always-available, no-AI insight (core flow must work without Groq)."""
    if language == "it":
        return f"{creator_name} e {invitee_name} sono allineati al {overall_pct}%: due modi diversi di guardare allo stesso dilemma."
    return f"{creator_name} and {invitee_name} agree {overall_pct}% of the time: two different lenses on the same dilemma."


def _generate_duel_pair_insight(
    creator_name: str, invitee_name: str, compatibility: dict[str, Any], language: str,
) -> str:
    """TASK-135: one short AI-enriched line about what this specific pairing
    means, generated once and cached on the challenge record (never
    regenerated on every /compare call, per the cost rule) - enrichment only,
    same 'persist and reuse AI output' pattern as the Party Room group
    verdict (_generate_party_group_verdict) and the main Results screen's
    verdict (TASK-121). The prompt receives only archetype names and
    aggregate percentages, never per-dilemma answers/choices - TASK-39
    deliberately never exposes those, even to the two participants
    themselves. Falls back to a plain, factual sentence if Groq is
    unavailable or fails."""
    overall_pct = compatibility.get("overallAgreementPct", 0)
    try:
        api_key = get_groq_api_key()
        if language == "it":
            prompt_content = (
                f'Due persone hanno appena completato un Moral Duel: {creator_name} contro {invitee_name}. '
                f'Sono allineati al {overall_pct}% complessivo. La dimensione dove concordano di piu\' e\' '
                f'"{compatibility.get("mostAlignedDimension")}", quella dove divergono di piu\' e\' '
                f'"{compatibility.get("mostDivergentDimension")}". '
                f'Scrivi UNA sola frase breve e incisiva (massimo 30 parole) su cosa dice questo abbinamento della loro relazione morale, '
                f'nel tono "Moral Torture Machine" - leggermente oscuro, arguto, perspicace. '
                f'Non inventare fatti su di loro, non nominare risposte specifiche. Restituisci solo la frase, senza virgolette ne\' JSON.'
            )
        else:
            prompt_content = (
                f'Two people just completed a Moral Duel: {creator_name} versus {invitee_name}. '
                f'They agree {overall_pct}% overall. The dimension where they align most is '
                f'"{compatibility.get("mostAlignedDimension")}", the one where they diverge most is '
                f'"{compatibility.get("mostDivergentDimension")}". '
                f'Write ONE short, punchy sentence (max 30 words) about what this pairing says about their moral relationship, '
                f'in the "Moral Torture Machine" tone - slightly dark, wry, insightful. '
                f'Do not invent facts about them, do not name specific answers. Return only the sentence, no quotes, no JSON.'
            )
        payload = {
            # "model" is set by call_groq_api_with_fallback from MODEL_FALLBACK_CHAIN.
            "messages": [{"role": "user", "content": prompt_content}],
        }
        result = call_groq_api_with_fallback(payload=payload, api_key=api_key, operation="Duel pair insight")
        text = result['choices'][0]['message']['content'].strip()
        return text or _fallback_duel_pair_insight(creator_name, invitee_name, overall_pct, language)
    except Exception:
        logger.exception("Failed to generate duel pair insight, using fallback")
        return _fallback_duel_pair_insight(creator_name, invitee_name, overall_pct, language)


@app.get("/challenges/{token}/compare")
async def compare_challenge(token: str, request: Request, language: str = "en"):
    """Symmetric, deterministic comparison (TASK-37/39), unlocked only once
    both participants have submitted. Never exposes raw per-dilemma answers,
    only archetypes and aggregate dimension compatibility."""
    challenge = get_challenge_or_404(token)
    if challenge["status"] != "completed":
        raise HTTPException(status_code=409, detail="This challenge is not completed yet")

    creator_participant = get_participant(token, "creator")
    invitee_participant = get_participant(token, "invitee")
    creator_profile = get_profile_or_404(creator_participant["profilePublicId"])
    invitee_profile = get_profile_or_404(invitee_participant["profilePublicId"])

    creator_averages = json.loads(creator_profile["dimensionAverages"])
    invitee_averages = json.loads(invitee_profile["dimensionAverages"])
    creator_archetype = assign_archetype(creator_averages, language=language)
    invitee_archetype = assign_archetype(invitee_averages, language=language)
    compatibility = compute_compatibility(creator_averages, invitee_averages)

    # TASK-176: this page is intentionally viewable by anyone with the token
    # (no require_anonymous_user_id gate, unlike rematch/join), so the caller
    # may be a spectator rather than a participant. The header is read
    # optionally, never required, to keep that public-viewing behavior
    # unchanged; the frontend uses this flag to only show the Rematch action
    # to someone rematch would actually work for.
    caller_anonymous_user_id = request.headers.get("X-Anonymous-User-Id")
    is_participant = bool(caller_anonymous_user_id) and caller_anonymous_user_id in {
        creator_participant.get("anonymousUserId"),
        invitee_participant.get("anonymousUserId"),
    }
    is_creator = is_participant and caller_anonymous_user_id == creator_participant.get("anonymousUserId")
    # TASK-391: the creator can keep sending the same link, and whoever was
    # only shown this comparison can play the same creator.
    group_is_joinable = (is_creator or not is_participant) and _group_duel_is_joinable(_group_duel_root(challenge))

    _track_duel_event(request, "challenge_compared", {"overall_agreement_pct": compatibility["overallAgreementPct"]})
    response = {
        "challengeToken": token,
        "creator": {"archetype": creator_archetype},
        "invitee": {"archetype": invitee_archetype},
        "compatibility": compatibility,
        "pairInsightUnlocked": False,
        "isParticipant": is_participant,
        "group": _group_duel_summary(challenge, creator_averages, is_creator, language),
        "canJoin": group_is_joinable and not is_participant,
        "shareToken": (challenge.get("groupToken") or token) if group_is_joinable and is_creator else None,
    }

    # TASK-135/TASK-14: the pair insight is the login incentive - unlocked
    # only for an authenticated caller, generated once and cached on the
    # challenge record itself. Anonymous callers keep the full aggregate
    # comparison above for free (do not regress the existing completion
    # rate); they just don't get this one extra sentence.
    if get_optional_user(request) is not None:
        pair_insight = challenge.get("pairInsight")
        if not pair_insight:
            pair_insight = _generate_duel_pair_insight(
                creator_archetype["name"], invitee_archetype["name"], compatibility, language,
            )
            try:
                challenges_table.update_item(
                    Key={"challengeToken": token},
                    UpdateExpression="SET pairInsight = :insight",
                    ConditionExpression="attribute_not_exists(pairInsight)",
                    ExpressionAttributeValues={":insight": pair_insight},
                )
            except ClientError as error:
                if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                    pair_insight = get_challenge_or_404(token).get("pairInsight", pair_insight)
                else:
                    raise
        response["pairInsight"] = pair_insight
        response["pairInsightUnlocked"] = True

    return response

@app.post("/challenges/{token}/revoke")
async def revoke_challenge(token: str, request: Request):
    """Let the creator revoke their own not-yet-completed challenge (TASK-34
    AC1). Revoking a completed challenge would retroactively hide an unlocked
    comparison from the invitee, so it is not allowed."""
    anonymous_user_id = require_anonymous_user_id(request)
    challenge = get_challenge_or_404(token)
    if challenge["status"] == "completed":
        raise HTTPException(status_code=409, detail="A completed challenge cannot be revoked")

    creator_participant = get_participant(token, "creator")
    if not creator_participant or creator_participant["anonymousUserId"] != anonymous_user_id:
        raise HTTPException(status_code=403, detail="Only the creator can revoke this challenge")

    challenges_table.update_item(
        Key={"challengeToken": token},
        UpdateExpression="SET #status = :revoked",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={":revoked": "revoked"},
    )
    _track_duel_event(request, "challenge_revoked")
    return {"challengeToken": token, "status": "revoked"}

DUEL_REMATCH_PUSH_COPY = {
    "en": ("Rematch?", "Your Duel opponent wants another round."),
    "it": ("Rivincita?", "Il tuo avversario del Duel vuole un altro round."),
}


def _notify_duel_rematch(
    request: Request, previous_token: str, new_token: str, language: str, caller_anonymous_user_id: str,
) -> None:
    """TASK-377: tell the *other* participant of the finished Duel that the
    caller asked for a rematch. Best-effort for the same reason as
    _notify_duel_creator_completed: the rematch already exists and must not
    fail over a notification. The text names nobody."""
    try:
        recipients = {
            participant["anonymousUserId"]
            for role in ("creator", "invitee")
            for participant in [get_participant(previous_token, role)]
            if participant and participant.get("anonymousUserId")
        } - {caller_anonymous_user_id}
        title, body = DUEL_REMATCH_PUSH_COPY.get(language, DUEL_REMATCH_PUSH_COPY["en"])
        for recipient in recipients:
            send_push_notification(
                request, recipient, title, body,
                {
                    "url": f"/challenge/{new_token}?utm_source=push&utm_medium=notification&utm_campaign=duel_rematch",
                    "tag": f"rematch-{new_token[:12]}",
                },
                trigger="duel_rematch",
                topic="duel",
            )
    except Exception:
        logger.exception("Could not send the Duel rematch push")


@app.post("/challenges/{token}/rematch")
async def rematch_challenge(token: str, request: Request):
    """Create a new challenge attributed to a completed one (TASK-39 AC2).
    Whichever participant calls this becomes the new challenge's creator.
    TASK-136: a rematch is a repeat Duel interaction, so it requires an
    account. TASK-403/ADR-176: except for a guest who has only ever played
    this one Duel, who can send one link of their own without it."""
    anonymous_user_id = require_anonymous_user_id(request)
    challenge = get_challenge_or_404(token)
    if challenge["status"] != "completed":
        raise HTTPException(status_code=409, detail="Only a completed challenge can be rematched")

    participant = get_participant(token, "creator")
    if not participant or participant["anonymousUserId"] != anonymous_user_id:
        participant = get_participant(token, "invitee")
        if not participant or participant["anonymousUserId"] != anonymous_user_id:
            raise HTTPException(status_code=403, detail="You were not part of this challenge")

    # Checked last, after confirming the challenge is completed and the
    # caller genuinely was a participant: a 409/403 on the resource itself
    # is more useful feedback than a login prompt for a request that would
    # have failed anyway.
    if get_optional_user(request) is not None:
        new_token = generate_public_token()
    else:
        if participant.get("role") != "invitee" or _has_prior_profile(
            anonymous_user_id, exclude_public_id=participant["profilePublicId"],
        ):
            _raise_login_required(request)
        new_token = _guest_own_duel_token(token, anonymous_user_id)
        existing = challenges_table.get_item(Key={"challengeToken": new_token}).get("Item")
        if existing:
            # Asking again finds the same link; once it is over, the next one
            # needs an account.
            if existing["status"] == "revoked" or int(time.time()) > int(existing.get("expirationTime") or 0):
                _raise_login_required(request)
            return {"challengeToken": new_token, "status": existing["status"]}

    now = int(time.time() * 1000)
    expires_at = int(time.time()) + CHALLENGE_TTL_SECONDS
    challenges_table.put_item(Item={
        "challengeToken": new_token,
        "creatorProfileId": participant["profilePublicId"],
        "dilemmaBaseIds": challenge["dilemmaBaseIds"],
        "language": challenge["language"],
        "status": "open",
        "createdAt": now,
        "expirationTime": expires_at,
        "rematchOfToken": token,
    })
    challenge_participants_table.put_item(Item={
        "challengeToken": new_token,
        "role": "creator",
        "anonymousUserId": anonymous_user_id,
        "profilePublicId": participant["profilePublicId"],
        "submittedAt": now,
        "expirationTime": expires_at,
    })
    _track_duel_event(request, "challenge_rematch_created", {"rematch_of_token": token})
    _notify_duel_rematch(request, token, new_token, challenge["language"], anonymous_user_id)
    return {"challengeToken": new_token, "status": "open"}


# ===== Party Room (TASK-46/47, ADR-050: HTTP polling, no WebSocket) =====
#
# Rooms advance lazily: there is no dedicated "advance to next round" call.
# Every read (GET room state) or write (join/vote) first runs
# _advance_party_room_if_due(), which moves lobby -> question -> reveal ->
# question... -> completed purely from stored timestamps and vote counts, so
# no single client (in particular not the host's) needs to stay foregrounded
# for the room to progress. A conditional DynamoDB update makes a concurrent
# double-advance from multiple simultaneous pollers a no-op rather than a bug.

def _generate_room_code() -> str:
    return "".join(secrets.choice(PARTY_ROOM_CODE_ALPHABET) for _ in range(PARTY_ROOM_CODE_LENGTH))


def _pick_random_dilemma_base_ids(language: str, count: int) -> list[str]:
    """Sample `count` distinct dilemma base ids once, up front, so every
    participant in the room answers the identical set (unlike Duel, where
    dilemmas come from whichever profile the creator already completed)."""
    # TASK-302/ADR-137: same Query-instead-of-unpaginated-Scan fix as
    # get_dilemma, via the same LanguageIndex GSI.
    items = _query_all(
        table,
        IndexName="LanguageIndex",
        KeyConditionExpression="#lang = :language",
        ExpressionAttributeNames={"#lang": "language"},
        ExpressionAttributeValues={":language": language},
    )
    suffix = f"-{language}"
    base_ids = sorted({
        item['_id'][:-len(suffix)] for item in items
        if item.get('_id', '').endswith(suffix)
    })
    if not base_ids:
        raise HTTPException(status_code=404, detail=f"No dilemmas found for language: {language}")
    if len(base_ids) <= count:
        return base_ids
    return random.sample(base_ids, count)


def get_room_or_404(room_code: str) -> dict[str, Any]:
    """Normalizes DynamoDB Decimal fields (currentRoundIndex, phaseEndsAt, ...)
    to native int/float here, once, so every caller can use them directly -
    e.g. as a list index - without re-converting."""
    response = party_rooms_table.get_item(Key={"roomCode": room_code})
    item = response.get("Item")
    if not item:
        raise HTTPException(status_code=404, detail="Room not found")
    # TASK-199: a tombstone left by _delete_party_data has none of a real
    # room's fields (dilemmaBaseIds, currentRoundIndex, ...), so this must be
    # caught before any caller tries to read them - same reasoning as the
    # expiration check just below, checked first for the more specific detail.
    if item.get("status") == "participant_left":
        raise HTTPException(status_code=410, detail="A participant left the platform and this game has ended")
    expiration = item.get("expirationTime")
    if expiration and int(time.time()) > int(expiration):
        raise HTTPException(status_code=410, detail="This room has expired")
    return decimal_to_native(item)


_party_room_read_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _get_room_cached(room_code: str) -> dict[str, Any]:
    """Read-through cache for get_party_room only - see
    PARTY_ROOM_READ_CACHE_TTL_SECONDS above. Only successful lookups are
    cached; a 404/410/tombstone always goes straight to get_room_or_404 so
    its exception behavior is untouched."""
    now = time.monotonic()
    cached = _party_room_read_cache.get(room_code)
    if cached and cached[0] > now:
        return cached[1]
    room = get_room_or_404(room_code)
    _cache_room(room_code, room, now)
    return room


def _cache_room(room_code: str, room: dict[str, Any], now: float | None = None) -> None:
    _party_room_read_cache[room_code] = (
        (now if now is not None else time.monotonic()) + PARTY_ROOM_READ_CACHE_TTL_SECONDS,
        room,
    )


def _list_party_participants(room_code: str) -> list[dict[str, Any]]:
    response = party_participants_table.query(
        KeyConditionExpression="roomCode = :room",
        ExpressionAttributeValues={":room": room_code},
    )
    return [decimal_to_native(item) for item in response.get("Items", [])]


def _party_room_vote_tally_attr(round_key: str, choice: str) -> str:
    """DynamoDB's ADD action only supports top-level attributes, not a
    nested document path (confirmed against the real table - `ADD
    voteTallyByRound.#round.#choice :one` fails; `daily_moral_crime_votes`'s
    own existing `ADD #votes :increment` elsewhere in this file is only
    ever a bare top-level name for the same reason). So each round/choice
    pair gets its own dynamically-named top-level attribute instead of a
    nested map."""
    return f"voteTally_{round_key}_{choice}"


def _party_room_round_tally(room: dict[str, Any], round_key: str) -> dict[str, int]:
    return {
        "first": room.get(_party_room_vote_tally_attr(round_key, "first"), 0),
        "second": room.get(_party_room_vote_tally_attr(round_key, "second"), 0),
    }


def _advance_party_room_if_due(room: dict[str, Any]) -> dict[str, Any]:
    """Move the room to its next phase if it's actually due. TASK-123: no
    visible timer drives this - "question" only ends once everyone has
    voted, and "reveal" only ends when the host explicitly requests it
    (see advance_party_room below). PARTY_ROOM_SAFETY_TIMEOUT_MS is purely a
    fallback so an abandoned room (someone never votes, the host never
    returns) doesn't stay open forever; it is never shown as a countdown.
    Safe to call from every read and write."""
    if room["status"] not in ("question", "reveal"):
        return room

    now_ms = int(time.time() * 1000)
    phase_ends_at = int(room["phaseEndsAt"])
    due = now_ms >= phase_ends_at

    if room["status"] == "question" and not due:
        # TASK-270 follow-up: reads the counters already sitting on `room`
        # (voteTally_*/participantCount, maintained by submit_party_vote and
        # join_party_room) instead of Query-ing every participant - this
        # function runs on every single poll while status is "question", so
        # removing that Query here is the single biggest cut to Party Room's
        # DynamoDB read volume.
        round_key = str(room["currentRoundIndex"])
        tally = _party_room_round_tally(room, round_key)
        voted = sum(tally.values())
        participant_count = room.get("participantCount", 0)
        due = participant_count > 0 and voted >= participant_count

    if room["status"] == "reveal" and not due:
        due = bool(room.get("hostAdvanceRequested"))

    if not due:
        return room

    expected_status = room["status"]
    if room["status"] == "question":
        update_expression = "SET #status = :newStatus, phaseEndsAt = :ends, hostAdvanceRequested = :false"
        expression_values = {
            ":newStatus": "reveal",
            ":ends": now_ms + PARTY_ROOM_SAFETY_TIMEOUT_MS,
            ":false": False,
        }
    else:
        next_index = room["currentRoundIndex"] + 1
        if next_index < len(room["dilemmaBaseIds"]):
            update_expression = (
                "SET #status = :newStatus, currentRoundIndex = :idx, "
                "phaseEndsAt = :ends, hostAdvanceRequested = :false"
            )
            expression_values = {
                ":newStatus": "question",
                ":idx": next_index,
                ":ends": now_ms + PARTY_ROOM_SAFETY_TIMEOUT_MS,
                ":false": False,
            }
        else:
            update_expression = "SET #status = :newStatus"
            expression_values = {":newStatus": "completed"}

    try:
        response = party_rooms_table.update_item(
            Key={"roomCode": room["roomCode"]},
            UpdateExpression=update_expression,
            ConditionExpression="#status = :expectedStatus",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                **expression_values,
                ":expectedStatus": expected_status,
            },
            ReturnValues="ALL_NEW",
        )
        return decimal_to_native(response["Attributes"])
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            # Another concurrent poller already advanced it; re-read instead of
            # trusting our stale in-memory copy.
            return get_room_or_404(room["roomCode"])
        raise


@app.post("/party-rooms")
async def create_party_room(create_request: CreatePartyRoomRequest, request: Request):
    """Host creates a room (TASK-46). Anonymous-first, like every other core
    endpoint: only the existing X-Anonymous-User-Id identity is required."""
    anonymous_user_id = require_anonymous_user_id(request)

    chapter_key = None
    if create_request.chapterSlug is not None:
        # TASK-291: a printed gamebook QR always names its own chapter's
        # party slug server-side - resolved here rather than trusting a
        # client-supplied dilemma list, so the solo/party QR pair of one
        # chapter can never open different dilemmas.
        resolved = _resolve_gamebook_slug(create_request.chapterSlug)
        if resolved is None:
            raise HTTPException(status_code=404, detail="Unknown gamebook chapter")
        chapter_key, mode, dilemma_base_ids = resolved
        if mode != "party":
            raise HTTPException(status_code=400, detail="This chapter slug opens a solo Evaluation, not a Party Room")
    else:
        dilemma_base_ids = _pick_random_dilemma_base_ids(create_request.language, create_request.dilemmaCount)

    now = int(time.time() * 1000)
    expiration_time = int(time.time()) + PARTY_ROOM_TTL_SECONDS
    room_code = None
    for _ in range(10):
        candidate = _generate_room_code()
        try:
            room_item = {
                "roomCode": candidate,
                "hostParticipantId": anonymous_user_id,
                "status": "lobby",
                "language": create_request.language,
                "dilemmaBaseIds": dilemma_base_ids,
                "currentRoundIndex": 0,
                "phaseEndsAt": 0,
                "hostAdvanceRequested": False,
                "createdAt": now,
                "expirationTime": expiration_time,
                # TASK-270 follow-up: participantCount is kept on the
                # room item so the hot polling/advance paths never need
                # to Query every participant just to answer "how many" -
                # see join_party_room. Per-round vote tallies (see
                # _party_room_vote_tally_attr) need no initialization
                # here: ADD creates each one at 0 the first time a vote
                # touches it.
                "participantCount": 1,
            }
            if chapter_key is not None:
                room_item["chapterKey"] = chapter_key
            party_rooms_table.put_item(
                Item=room_item,
                ConditionExpression="attribute_not_exists(roomCode)",
            )
            room_code = candidate
            break
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                raise
    if not room_code:
        raise HTTPException(status_code=503, detail="Could not allocate a room code, please retry")

    party_participants_table.put_item(Item={
        "roomCode": room_code,
        "participantId": anonymous_user_id,
        "displayName": create_request.displayName,
        "isHost": True,
        "joinedAt": now,
        "votes": {},
        "expirationTime": expiration_time,
    })
    track_data = {"dilemma_count": len(dilemma_base_ids)}
    if chapter_key is not None:
        track_data["chapter_key"] = chapter_key
    _track_duel_event(request, "party_room_created", track_data)
    return {"roomCode": room_code, "participantId": anonymous_user_id, "status": "lobby"}


@app.post("/party-rooms/{room_code}/join")
async def join_party_room(room_code: str, join_request: JoinPartyRoomRequest, request: Request):
    """Idempotent for the same identity (a rejoin/refresh is a no-op). Someone
    who arrives after the start still gets in and votes from the current round,
    or from the next one during a reveal (TASK-401); refused once there is no
    round left to vote in, or when the room is full."""
    anonymous_user_id = require_anonymous_user_id(request)
    room = get_room_or_404(room_code)
    existing = party_participants_table.get_item(
        Key={"roomCode": room_code, "participantId": anonymous_user_id}
    ).get("Item")
    if existing:
        return {"roomCode": room_code, "participantId": anonymous_user_id, "status": room["status"]}

    is_last_round = room["currentRoundIndex"] + 1 >= len(room["dilemmaBaseIds"])
    if room["status"] == "completed" or (room["status"] == "reveal" and is_last_round):
        raise HTTPException(status_code=409, detail="This game is already over")

    participants = _list_party_participants(room_code)
    if len(participants) >= PARTY_ROOM_MAX_PARTICIPANTS:
        raise HTTPException(status_code=409, detail="This room is full")

    party_participants_table.put_item(Item={
        "roomCode": room_code,
        "participantId": anonymous_user_id,
        "displayName": join_request.displayName,
        "isHost": False,
        "joinedAt": int(time.time() * 1000),
        "votes": {},
        "expirationTime": room["expirationTime"],
    })
    # TASK-270 follow-up: keeps participantCount authoritative on the room
    # item without a Query - only reached on a genuine new join, guarded by
    # the idempotent `if existing:` return above, so a rejoin/refresh never
    # double-counts.
    party_rooms_table.update_item(
        Key={"roomCode": room_code},
        UpdateExpression="ADD participantCount :one",
        ExpressionAttributeValues={":one": 1},
    )
    _track_duel_event(request, "party_room_joined", {
        "room_code": room_code, "joined_late": room["status"] != "lobby",
    })
    return {"roomCode": room_code, "participantId": anonymous_user_id, "status": room["status"]}


@app.post("/party-rooms/{room_code}/start")
async def start_party_room(room_code: str, request: Request):
    """Host-only. Requires the minimum participant count (TASK-47)."""
    anonymous_user_id = require_anonymous_user_id(request)
    room = get_room_or_404(room_code)
    if room["hostParticipantId"] != anonymous_user_id:
        raise HTTPException(status_code=403, detail="Only the host can start this room")
    if room["status"] != "lobby":
        raise HTTPException(status_code=409, detail="This room has already started")

    participants = _list_party_participants(room_code)
    if len(participants) < PARTY_ROOM_MIN_PARTICIPANTS_TO_START:
        raise HTTPException(
            status_code=400,
            detail=f"At least {PARTY_ROOM_MIN_PARTICIPANTS_TO_START} participants are required to start",
        )

    now_ms = int(time.time() * 1000)
    try:
        party_rooms_table.update_item(
            Key={"roomCode": room_code},
            UpdateExpression="SET #status = :question, phaseEndsAt = :ends",
            ConditionExpression="#status = :lobby",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":question": "question",
                ":lobby": "lobby",
                ":ends": now_ms + PARTY_ROOM_SAFETY_TIMEOUT_MS,
            },
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            raise HTTPException(status_code=409, detail="This room has already started")
        raise
    _track_duel_event(request, "party_room_started", {"room_code": room_code, "participant_count": len(participants)})
    return {"roomCode": room_code, "status": "question"}


@app.post("/party-rooms/{room_code}/advance")
async def advance_party_room(room_code: str, request: Request):
    """Host-only (TASK-123): the reveal phase has no timer, so this is the
    only way it ends under normal play - the safety-net timeout in
    _advance_party_room_if_due only exists for an abandoned room."""
    anonymous_user_id = require_anonymous_user_id(request)
    room = get_room_or_404(room_code)
    if room["hostParticipantId"] != anonymous_user_id:
        raise HTTPException(status_code=403, detail="Only the host can advance to the next round")
    if room["status"] != "reveal":
        raise HTTPException(status_code=409, detail="Can only advance during the reveal phase")

    try:
        party_rooms_table.update_item(
            Key={"roomCode": room_code},
            UpdateExpression="SET hostAdvanceRequested = :true",
            ConditionExpression="#status = :reveal",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={":true": True, ":reveal": "reveal"},
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            raise HTTPException(status_code=409, detail="Can only advance during the reveal phase")
        raise

    room = _advance_party_room_if_due(get_room_or_404(room_code))
    _track_duel_event(request, "party_room_advanced", {"room_code": room_code})
    return {"roomCode": room_code, "status": room["status"], "currentRoundIndex": room["currentRoundIndex"]}


@app.post("/party-rooms/{room_code}/vote")
async def submit_party_vote(room_code: str, vote_request: SubmitPartyVoteRequest, request: Request):
    """Immutable once cast per round, enforced by DynamoDB (not just app
    logic), mirroring Duel's submit guard (ADR-038)."""
    anonymous_user_id = require_anonymous_user_id(request)
    room = get_room_or_404(room_code)
    room = _advance_party_room_if_due(room)
    if room["status"] != "question":
        raise HTTPException(status_code=409, detail="Voting is not open for this room right now")

    participant = party_participants_table.get_item(
        Key={"roomCode": room_code, "participantId": anonymous_user_id}
    ).get("Item")
    if not participant:
        raise HTTPException(status_code=403, detail="Join this room before voting")

    round_key = str(room["currentRoundIndex"])
    try:
        party_participants_table.update_item(
            Key={"roomCode": room_code, "participantId": anonymous_user_id},
            UpdateExpression="SET votes.#round = :vote",
            ConditionExpression="attribute_not_exists(votes.#round)",
            ExpressionAttributeNames={"#round": round_key},
            ExpressionAttributeValues={
                # chosenValues is stored as a JSON string, not a native Map -
                # boto3's resource API rejects raw Python floats in DynamoDB
                # attributes (they'd need converting to Decimal), and this
                # matches the same json.dumps pattern already used for
                # dimensionAverages on moral_profiles_table.
                ":vote": {
                    "choice": vote_request.choice,
                    "chosenValues": json.dumps(vote_request.chosenValues, separators=(",", ":")),
                },
            },
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            raise HTTPException(status_code=409, detail="You already voted this round")
        raise

    # TASK-270 follow-up: mirrors the just-cast vote into a counter on the
    # room item (a different table, so a separate write - not the same call
    # as the ConditionExpression above, which is what actually enforces
    # immutability). This is a fast-path signal only: the participant row
    # above stays the source of truth for the vote itself, so if this second
    # write ever failed, the round simply falls back to the safety-net
    # timeout instead of ending early - never a correctness issue.
    party_rooms_table.update_item(
        Key={"roomCode": room_code},
        UpdateExpression="ADD #tally :one",
        ExpressionAttributeNames={"#tally": _party_room_vote_tally_attr(round_key, vote_request.choice)},
        ExpressionAttributeValues={":one": 1},
    )

    room = _advance_party_room_if_due(get_room_or_404(room_code))
    _track_duel_event(request, "party_room_vote_cast", {"room_code": room_code, "round_index": room["currentRoundIndex"]})
    return {"roomCode": room_code, "status": room["status"], "currentRoundIndex": room["currentRoundIndex"]}


def _party_room_participant_summary(
    participant: dict[str, Any],
    caller_anonymous_user_id: str,
    archetype: dict[str, Any] | None = None,
    personal: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Never returns the raw anonymous_user_id to other participants (it's an
    internal identifier, same rule as everywhere else in the product) - only
    whether this entry is the caller themselves. TASK-211: `personal` (own
    dimension averages + personal AI verdict) is only ever attached when this
    entry is the caller's own - the `summary["isCaller"]` check below is a
    second guard on top of the caller only ever passing `personal` for their
    own index in the first place, so another participant's averages can
    never leak through this function even if a future caller mispasses it."""
    summary = {
        "isCaller": participant["participantId"] == caller_anonymous_user_id,
        "displayName": participant["displayName"],
        "isHost": participant.get("isHost", False),
    }
    if archetype:
        summary["archetype"] = archetype
    if personal and summary["isCaller"]:
        summary["averages"] = personal["averages"]
        summary["personalVerdict"] = personal["verdict"]
    return summary


def _fallback_party_personal_verdict(archetype_name: str, language: str) -> str:
    """Always-available, no-AI verdict (core flow must work without Groq)."""
    if language == "it":
        return f"Il tuo archetipo in questa stanza: {archetype_name}."
    return f"Your archetype in this room: {archetype_name}."


def _generate_party_personal_verdict(archetype: dict[str, Any], averages: dict[str, float], language: str) -> str:
    """TASK-211: one short, caustic, second-person verdict for a single
    participant's own Party Room session - same persist-once/never-regenerate
    pattern as `_generate_party_group_verdict`/`_generate_duel_pair_insight`,
    generated once and cached on that participant's own `party_participants`
    row. The prompt receives only the already-assigned archetype and the six
    dimension averages, never raw per-dilemma answers/choices - TASK-39 never
    exposes those, even to the participant themselves. Falls back to a plain,
    factual sentence if Groq is unavailable or fails."""
    dimension_summary = ", ".join(f"{key}: {value}" for key, value in averages.items())
    try:
        api_key = get_groq_api_key()
        if language == "it":
            prompt_content = (
                f'Una persona ha appena giocato una sessione di Party Room di dilemmi morali. '
                f'Un motore deterministico separato le ha gia\' assegnato l\'archetipo morale '
                f'"{archetype["name"]}", descritto cosi\': {archetype["description"]} '
                f'I suoi punteggi medi attraverso le categorie morali in questa sessione sono: {dimension_summary}. '
                f'Scrivi UNA sola frase breve e incisiva (massimo 30 parole), rivolta direttamente a lei (usa "tu"), '
                f'che elabori cosa questo archetipo dice del suo carattere in questa sessione, '
                f'nel tono "Moral Torture Machine" - leggermente oscuro, arguto, perspicace. '
                f'Non inventare fatti su di lei, non nominare risposte specifiche ai dilemmi. '
                f'Restituisci solo la frase, senza virgolette ne\' JSON.'
            )
        else:
            prompt_content = (
                f'A person just finished a Party Room session of moral dilemmas. '
                f'A separate deterministic engine already assigned them the moral archetype '
                f'"{archetype["name"]}", described like this: {archetype["description"]} '
                f'Their average scores across the moral categories this session are: {dimension_summary}. '
                f'Write ONE short, punchy sentence (max 30 words), addressed directly to them ("you"), '
                f'elaborating on what this archetype says about their character this session, '
                f'in the "Moral Torture Machine" tone - slightly dark, wry, insightful. '
                f'Do not invent facts about them, do not name specific dilemma answers. '
                f'Return only the sentence, no quotes, no JSON.'
            )
        payload = {
            # "model" is set by call_groq_api_with_fallback from MODEL_FALLBACK_CHAIN.
            "messages": [{"role": "user", "content": prompt_content}],
        }
        result = call_groq_api_with_fallback(payload=payload, api_key=api_key, operation="Party personal verdict")
        text = result['choices'][0]['message']['content'].strip()
        return text or _fallback_party_personal_verdict(archetype["name"], language)
    except Exception:
        logger.exception("Failed to generate party personal verdict, using fallback")
        return _fallback_party_personal_verdict(archetype["name"], language)


def _party_room_votes_by_round(participants: list, dilemma_count: int) -> list:
    tallies = []
    for round_index in range(dilemma_count):
        round_key = str(round_index)
        first = sum(1 for p in participants if p.get("votes", {}).get(round_key, {}).get("choice") == "first")
        second = sum(1 for p in participants if p.get("votes", {}).get(round_key, {}).get("choice") == "second")
        tallies.append({"first": first, "second": second})
    return tallies


def _fallback_party_group_verdict(archetype_names: list, language: str) -> str:
    """Always-available, no-AI verdict (core flow must work without Groq)."""
    unique_count = len(set(archetype_names))
    if language == "it":
        return f"{len(archetype_names)} persone, {unique_count} archetipi morali diversi nella stessa stanza."
    return f"{len(archetype_names)} people, {unique_count} different moral archetypes in the same room."


def _generate_party_group_verdict(archetype_names: list, language: str) -> str:
    """TASK-123: one short AI-enriched line about the group as a whole,
    generated once and cached on the room record (never regenerated on every
    poll, per the cost rule) - enrichment only, the archetypes themselves
    stay entirely deterministic (ADR-003/025). Falls back to a plain,
    factual sentence if Groq is unavailable or fails."""
    if not archetype_names:
        return _fallback_party_group_verdict(archetype_names, language)
    try:
        api_key = get_groq_api_key()
        archetype_list = ", ".join(archetype_names)
        if language == "it":
            prompt_content = (
                f'Un gruppo di {len(archetype_names)} persone ha appena giocato insieme a un party game di dilemmi morali. '
                f'A ciascuno e\' stato assegnato uno di questi archetipi morali, in base alle risposte date: {archetype_list}. '
                f'Scrivi UNA sola frase breve e incisiva (massimo 25 parole) che catturi il carattere morale collettivo di questo gruppo, '
                f'nel tono "Moral Torture Machine" - leggermente oscuro, arguto, perspicace. '
                f'Non nominare nessuno individualmente, non inventare nomi. Restituisci solo la frase, senza virgolette ne\' JSON.'
            )
        else:
            prompt_content = (
                f'A group of {len(archetype_names)} people just played a moral-dilemma party game together. '
                f'Each was assigned one of these moral archetypes based on their answers: {archetype_list}. '
                f'Write ONE short, punchy sentence (max 25 words) capturing this group\'s collective moral character, '
                f'in the "Moral Torture Machine" tone - slightly dark, wry, insightful. '
                f'Do not name anyone individually, do not invent names. Return only the sentence, no quotes, no JSON.'
            )
        payload = {
            # "model" is set by call_groq_api_with_fallback from MODEL_FALLBACK_CHAIN.
            "messages": [{"role": "user", "content": prompt_content}],
        }
        result = call_groq_api_with_fallback(payload=payload, api_key=api_key, operation="Party group verdict")
        text = result['choices'][0]['message']['content'].strip()
        return text or _fallback_party_group_verdict(archetype_names, language)
    except Exception:
        logger.exception("Failed to generate party group verdict, using fallback")
        return _fallback_party_group_verdict(archetype_names, language)


@app.get("/party-rooms/{room_code}")
async def get_party_room(room_code: str, request: Request, language: str = "en"):
    """Polled repeatedly by every client in the room (lobby, each round, and
    the final screen) - this single endpoint carries the room's entire
    visible state so the frontend never needs a second call to stay in sync."""
    anonymous_user_id = require_anonymous_user_id(request)
    room = _get_room_cached(room_code)
    room = _advance_party_room_if_due(room)
    # Re-cache with whatever _advance_party_room_if_due just returned (a
    # fresh read if it made a transition, the same object otherwise), so the
    # next poll within the TTL window - possibly from a different
    # participant - sees the transition instead of the pre-advance state.
    _cache_room(room_code, room)
    is_completed = room["status"] == "completed"

    # TASK-270 follow-up (Party Room DynamoDB capacity): "question" is by far
    # the highest-volume phase - every participant polls this endpoint for
    # the whole time everyone is answering - and the frontend never reads
    # room.participants while status is "question" (confirmed against
    # PartyRoomScreen.jsx: the roster only ever renders in lobby/reveal/
    # completed). So only fetch the full roster (a Query across every
    # participant) when it's actually needed; during "question", a single
    # targeted GetItem on the caller's own row is enough for isHost/
    # hasVotedThisRound, and participantCount now comes from the counter
    # maintained on the room item itself (see join_party_room), not from
    # counting a list we no longer fetch.
    if room["status"] == "question":
        participants: list[dict[str, Any]] = []
        caller = decimal_to_native(
            party_participants_table.get_item(
                Key={"roomCode": room_code, "participantId": anonymous_user_id}
            ).get("Item") or {}
        ) or None
        caller_index = None
    else:
        participants = _list_party_participants(room_code)
        caller_index = next(
            (index for index, p in enumerate(participants) if p["participantId"] == anonymous_user_id), None,
        )
        caller = participants[caller_index] if caller_index is not None else None

    # TASK-48/123: participant-index keys, never the raw anonymous_user_id,
    # both for the awards computation and for referencing "which participant"
    # from the response - consistent with never exposing internal IDs.
    participant_averages_by_index: dict[int, dict[str, float]] = {}
    participant_choices_by_index: dict[int, dict[int, str]] = {}
    archetypes_by_index: dict[int, dict[str, Any]] = {}
    if is_completed:
        for index, participant in enumerate(participants):
            votes = participant.get("votes", {})
            answers = [json.loads(vote["chosenValues"]) for vote in votes.values()]
            if answers:
                averages = compute_dimension_averages(answers)
                participant_averages_by_index[index] = averages
                archetypes_by_index[index] = assign_archetype(averages, language=language)
            participant_choices_by_index[index] = {
                int(round_key): vote["choice"] for round_key, vote in votes.items()
            }

    # TASK-211: the caller's own six dimension averages plus a personal AI
    # verdict, generated once and cached on their own party_participants row
    # (attribute_not_exists conditional write, same never-regenerate pattern
    # as groupVerdict) - never computed or exposed for any other participant.
    caller_personal: dict[str, Any] | None = None
    if is_completed and caller is not None:
        caller_averages = participant_averages_by_index.get(caller_index)
        caller_archetype = archetypes_by_index.get(caller_index)
        if caller_averages and caller_archetype:
            personal_verdict = caller.get("personalVerdict")
            if not personal_verdict:
                personal_verdict = _generate_party_personal_verdict(caller_archetype, caller_averages, language)
                try:
                    party_participants_table.update_item(
                        Key={"roomCode": room_code, "participantId": anonymous_user_id},
                        UpdateExpression="SET personalVerdict = :verdict",
                        ConditionExpression="attribute_not_exists(personalVerdict)",
                        ExpressionAttributeValues={":verdict": personal_verdict},
                    )
                except ClientError as error:
                    if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                        # Another concurrent request already cached one first;
                        # use that instead of two different verdicts flip-flopping.
                        refreshed = party_participants_table.get_item(
                            Key={"roomCode": room_code, "participantId": anonymous_user_id},
                        ).get("Item")
                        if refreshed:
                            personal_verdict = decimal_to_native(refreshed).get("personalVerdict", personal_verdict)
                    else:
                        raise
            caller_personal = {"averages": caller_averages, "verdict": personal_verdict}

    response = {
        "roomCode": room_code,
        "status": room["status"],
        "language": room["language"],
        "isHost": bool(caller and caller.get("isHost")),
        "hasJoined": caller is not None,
        "participantCount": room.get("participantCount", len(participants)),
        "dilemmaCount": len(room["dilemmaBaseIds"]),
        # TASK-291 follow-up: a room created from a printed gamebook chapter
        # (see create_party_room's chapterSlug) - the frontend uses this to
        # suppress the dilemma text during play, since the physical page
        # already carries it and re-printing it on screen is redundant. Only
        # present at all for chapter-sourced rooms; absent/None otherwise.
        "chapterKey": room.get("chapterKey"),
        "currentRoundIndex": room["currentRoundIndex"],
        "phaseEndsAt": room["phaseEndsAt"] or None,
        "participants": [
            _party_room_participant_summary(
                p, anonymous_user_id, archetypes_by_index.get(index),
                caller_personal if index == caller_index else None,
            )
            for index, p in enumerate(participants)
        ],
    }

    if room["status"] in ("question", "reveal") and caller:
        round_key = str(room["currentRoundIndex"])
        current_base_id = room["dilemmaBaseIds"][room["currentRoundIndex"]]
        dilemma_key = f"{current_base_id}-{language}"
        dilemma_item = decimal_to_native(table.get_item(Key={"_id": dilemma_key}).get("Item") or {})
        response["currentDilemma"] = dilemma_item or None
        response["hasVotedThisRound"] = round_key in caller.get("votes", {})
        if room["status"] == "reveal":
            # Sourced from the same counter _advance_party_room_if_due uses,
            # not recomputed from `participants` - one fewer place this can
            # ever disagree.
            tally = _party_room_round_tally(room, round_key)
            response["roundResult"] = {
                "firstVotes": tally.get("first", 0),
                "secondVotes": tally.get("second", 0),
            }
            # TASK-123: show who voted what, not just the aggregate split -
            # people in the same room, more fun to see individually. Never
            # the raw participantId, same rule as everywhere else.
            response["roundVotes"] = [
                {
                    "displayName": p["displayName"],
                    "isCaller": p["participantId"] == anonymous_user_id,
                    "choice": p["votes"][round_key]["choice"],
                }
                for p in participants
                if round_key in p.get("votes", {})
            ]

    if is_completed:
        votes_by_round = _party_room_votes_by_round(participants, len(room["dilemmaBaseIds"]))
        # TASK-401: the awards that compare people need a comparable number of
        # answers. Someone who voted in fewer than half of the rounds keeps
        # their archetype but is left out of those comparisons.
        comparable_averages = {
            index: averages for index, averages in participant_averages_by_index.items()
            if len(participant_choices_by_index[index]) * 2 >= len(room["dilemmaBaseIds"])
        }
        awards = compute_party_room_awards(comparable_averages, votes_by_round, participant_choices_by_index)
        controversial_index = awards["mostControversialRoundIndex"]
        if controversial_index is not None:
            base_id = room["dilemmaBaseIds"][controversial_index]
            dilemma_item = decimal_to_native(
                table.get_item(Key={"_id": f"{base_id}-{language}"}).get("Item") or {}
            )
            round_tally = votes_by_round[controversial_index]
            awards["mostControversialDilemma"] = {
                "roundIndex": controversial_index,
                "dilemma": dilemma_item.get("dilemma"),
                "firstAnswer": dilemma_item.get("firstAnswer"),
                "secondAnswer": dilemma_item.get("secondAnswer"),
                # Same naming as the live "reveal" phase's roundResult.
                "firstVotes": round_tally["first"],
                "secondVotes": round_tally["second"],
            }
        response["awards"] = awards

        # TASK-210: an explicit archetype for the room as a whole, not just
        # the free-text AI verdict below - the mean of every participant's own
        # dimension averages, fed through the same deterministic
        # assign_archetype() used for each individual. Pure arithmetic (no
        # Groq call), so unlike groupVerdict it needs no caching.
        response["groupArchetype"] = (
            assign_archetype(compute_dimension_averages(list(participant_averages_by_index.values())), language=language)
            if participant_averages_by_index else None
        )

        # TASK-123 AC9: generate once, cache on the room, never regenerate.
        group_verdict = room.get("groupVerdict")
        if not group_verdict:
            group_verdict = _generate_party_group_verdict(
                [a["name"] for a in archetypes_by_index.values()], language,
            )
            try:
                party_rooms_table.update_item(
                    Key={"roomCode": room_code},
                    UpdateExpression="SET groupVerdict = :verdict",
                    ConditionExpression="attribute_not_exists(groupVerdict)",
                    ExpressionAttributeValues={":verdict": group_verdict},
                )
            except ClientError as error:
                if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                    # Another concurrent request already cached one first;
                    # use that instead of two different verdicts flip-flopping.
                    group_verdict = get_room_or_404(room_code).get("groupVerdict", group_verdict)
                else:
                    raise
        response["groupVerdict"] = group_verdict

    return response


PUSH_SUBSCRIPTION_TTL_SECONDS = 180 * 24 * 3600  # re-subscribing (or any successful send) refreshes it

# TASK-375: what a device can be subscribed to. A row saved before topics
# existed (TASK-275's first release) only ever asked for Duel news.
PUSH_TOPICS = ("duel", "daily")
PUSH_LEGACY_TOPICS = frozenset({"duel"})
# utm_campaign carried by each notification's link -> the topic it belongs to,
# so opening one can reset that topic's "ignored" counter.
PUSH_TRIGGER_TOPICS = {
    "duel_completed": "duel",
    "duel_rematch": "duel",
    "daily_digest": "daily",
}
# A device that ignores this many notifications in a row on a topic is
# switched off for that topic, so a bored user is not nagged forever.
PUSH_AUTO_SILENCE_AFTER = 3
# The Daily push only goes out while it is daytime on the device.
DAILY_PUSH_EARLIEST_LOCAL_HOUR = 9
DAILY_PUSH_LATEST_LOCAL_HOUR = 21
# Below this many votes a "you sided with the X%" line would be noise.
DAILY_PUSH_MIN_VERDICT_VOTES = 5


def _push_topics_of(subscription: dict[str, Any]) -> set[str]:
    topics = subscription.get("topics")
    return {str(topic) for topic in topics} if topics else set(PUSH_LEGACY_TOPICS)


def _unopened_attribute(topic: str) -> str:
    return f"unopened_{topic}"


def _push_key(subscription: dict[str, Any]) -> dict[str, Any]:
    return {
        "anonymousUserId": subscription["anonymousUserId"],
        "subscriptionId": subscription["subscriptionId"],
    }


def _update_existing_push_subscription(subscription: dict[str, Any], **update: Any) -> None:
    """update_item that never resurrects a row deleted in the meantime
    (e.g. pruned as stale or unsubscribed between our read and this write)."""
    try:
        push_subscriptions_table.update_item(
            Key=_push_key(subscription),
            ConditionExpression="attribute_exists(anonymousUserId)",
            **update,
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
            raise


def _remove_push_topic(subscription: dict[str, Any], topic: str) -> set[str]:
    """Drop one topic from a registration, deleting the row once none is left.
    Returns the topics that remain."""
    remaining = _push_topics_of(subscription) - {topic}
    if not remaining:
        push_subscriptions_table.delete_item(Key=_push_key(subscription))
    else:
        _update_existing_push_subscription(
            subscription,
            UpdateExpression="SET topics = :topics",
            ExpressionAttributeValues={":topics": remaining},
        )
    return remaining


def _bump_push_unopened(subscription: dict[str, Any], topic: str) -> None:
    try:
        _update_existing_push_subscription(
            subscription,
            UpdateExpression="ADD #unopened :one",
            ExpressionAttributeNames={"#unopened": _unopened_attribute(topic)},
            ExpressionAttributeValues={":one": 1},
        )
    except ClientError:
        logger.exception("Could not count an unopened push")


def _reset_push_unopened(anonymous_user_id: str, topic: str) -> int:
    """The person engaged with this topic, so forget the ignored notifications.
    Returns how many devices needed resetting."""
    attribute = _unopened_attribute(topic)
    reset = 0
    for subscription in push_subscriptions_table.query(
        KeyConditionExpression="anonymousUserId = :uid",
        ExpressionAttributeValues={":uid": anonymous_user_id},
    ).get("Items", []):
        if int(subscription.get(attribute, 0) or 0) > 0:
            _update_existing_push_subscription(
                subscription,
                UpdateExpression="SET #unopened = :zero",
                ExpressionAttributeNames={"#unopened": attribute},
                ExpressionAttributeValues={":zero": 0},
            )
            reset += 1
    return reset


def _push_subscription_id(identifier: str) -> str:
    """Deterministic id for one device's registration (sha256 of its
    endpoint for web_push, its token for fcm), so re-subscribing the same
    device overwrites its own row instead of accumulating duplicates - the
    idempotency TASK-274 AC#2 asks for."""
    return hashlib.sha256(identifier.encode("utf-8")).hexdigest()[:32]


def get_vapid_private_key() -> str:
    """Retrieve the VAPID private key (raw base64url P-256 scalar) from SSM,
    mirroring get_analytics_fingerprint_secret's caching/placeholder pattern."""
    global _vapid_private_key_cache

    if _vapid_private_key_cache is not None:
        return _vapid_private_key_cache

    local_key = os.getenv("VAPID_PRIVATE_KEY")
    if local_key and local_key != "SET_THIS_LATER":
        _vapid_private_key_cache = local_key
        return _vapid_private_key_cache

    if not VAPID_PRIVATE_KEY_SSM_NAME:
        raise HTTPException(status_code=503, detail="Web push is not configured")

    try:
        response = ssm_client.get_parameter(Name=VAPID_PRIVATE_KEY_SSM_NAME, WithDecryption=True)
        key = response["Parameter"]["Value"]
        if not key or key == "SET_THIS_LATER":
            raise ValueError("VAPID private key has not been initialized")
        _vapid_private_key_cache = key
        return _vapid_private_key_cache
    except HTTPException:
        raise
    except Exception as error:
        logger.error(f"Failed to retrieve VAPID private key: {error!s}")
        raise HTTPException(status_code=503, detail="Web push is not configured") from error


def _vapid_signer() -> Vapid:
    return Vapid.from_string(get_vapid_private_key())


def get_vapid_public_key() -> str:
    """Raw base64url uncompressed P-256 point - the exact shape the
    browser's pushManager.subscribe({applicationServerKey}) expects
    (TASK-275). Derived from the private key each call, nothing to keep in
    sync separately."""
    public_bytes = _vapid_signer().public_key.public_bytes(
        Encoding.X962, PublicFormat.UncompressedPoint
    )
    return b64urlencode(public_bytes)


def get_fcm_service_account() -> dict[str, Any]:
    """Retrieve the FCM/Firebase service account JSON from SSM. Not yet
    provisioned as of TASK-274 - no Firebase project exists in this stack
    yet. TASK-45 (native Android push) creates the project and sets
    FCM_SERVICE_ACCOUNT_SSM_NAME; until then this raises a clear 503 rather
    than silently no-op-ing."""
    global _fcm_service_account_cache

    if _fcm_service_account_cache is not None:
        return _fcm_service_account_cache

    if not FCM_SERVICE_ACCOUNT_SSM_NAME:
        raise HTTPException(status_code=503, detail="Native push (FCM) is not configured")

    try:
        response = ssm_client.get_parameter(Name=FCM_SERVICE_ACCOUNT_SSM_NAME, WithDecryption=True)
        raw = response["Parameter"]["Value"]
        if not raw or raw == "SET_THIS_LATER":
            raise ValueError("FCM service account has not been initialized")
        account = json.loads(raw)
        if not account.get("private_key") or not account.get("client_email") or not account.get("project_id"):
            raise ValueError("FCM service account JSON is missing required fields")
        _fcm_service_account_cache = account
        return _fcm_service_account_cache
    except HTTPException:
        raise
    except Exception as error:
        logger.error(f"Failed to retrieve FCM service account: {error!s}")
        raise HTTPException(status_code=503, detail="Native push (FCM) is not configured") from error


def _get_fcm_access_token() -> str:
    """Exchange the FCM service account for a short-lived OAuth2 bearer
    token via Google's own JWT-bearer flow (direct HTTP v1 API), reusing the
    PyJWT/cryptography dependency already installed for Cognito instead of
    pulling in the much heavier firebase-admin SDK just to sign one
    assertion."""
    now = int(time.time())
    if _fcm_access_token_cache["token"] and _fcm_access_token_cache["expiresAt"] > now + 60:
        return _fcm_access_token_cache["token"]

    service_account = get_fcm_service_account()
    claims = {
        "iss": service_account["client_email"],
        "scope": "https://www.googleapis.com/auth/firebase.messaging",
        "aud": "https://oauth2.googleapis.com/token",
        "iat": now,
        "exp": now + 3600,
    }
    assertion = jwt.encode(claims, service_account["private_key"], algorithm="RS256")
    try:
        response = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            },
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException as error:
        raise HTTPException(status_code=502, detail="Could not obtain an FCM access token") from error

    _fcm_access_token_cache["token"] = payload["access_token"]
    _fcm_access_token_cache["expiresAt"] = now + int(payload.get("expires_in", 3600))
    return _fcm_access_token_cache["token"]


class PushDeliveryError(Exception):
    """Raised by a channel sender. `stale=True` means the subscription
    itself is dead (410/404/UNREGISTERED) and should be pruned, not just
    logged as a transient failure."""

    def __init__(self, message: str, stale: bool = False):
        super().__init__(message)
        self.stale = stale


def _send_web_push(subscription: dict[str, Any], title: str, body: str, data: dict[str, Any]) -> None:
    endpoint = subscription["endpoint"]
    payload = json.dumps({"title": title, "body": body, "data": data}).encode("utf-8")
    parsed_endpoint = urlparse(endpoint)

    claims = {
        "sub": VAPID_SUBJECT,
        "aud": f"{parsed_endpoint.scheme}://{parsed_endpoint.netloc}",
        "exp": int(time.time()) + 12 * 3600,
    }
    headers = _vapid_signer().sign(claims)

    ephemeral_key = ec.generate_private_key(ec.SECP256R1())
    encrypted = http_ece.encrypt(
        payload,
        salt=None,
        private_key=ephemeral_key,
        dh=b64urldecode(subscription["p256dh"].encode("utf-8")),
        auth_secret=b64urldecode(subscription["authSecret"].encode("utf-8")),
        version="aes128gcm",
    )

    headers.update({
        "Content-Type": "application/octet-stream",
        "Content-Encoding": "aes128gcm",
        "TTL": "43200",
    })

    try:
        response = requests.post(endpoint, data=encrypted, headers=headers, timeout=10)
    except requests.RequestException as error:
        raise PushDeliveryError(str(error)) from error

    if response.status_code in (404, 410):
        raise PushDeliveryError(f"Push service rejected the subscription ({response.status_code})", stale=True)
    if response.status_code >= 400:
        raise PushDeliveryError(f"Push service returned {response.status_code}: {response.text[:200]}")


def _send_fcm(subscription: dict[str, Any], title: str, body: str, data: dict[str, Any]) -> None:
    service_account = get_fcm_service_account()
    access_token = _get_fcm_access_token()
    url = f"https://fcm.googleapis.com/v1/projects/{service_account['project_id']}/messages:send"
    message = {
        "message": {
            "token": subscription["fcmToken"],
            "notification": {"title": title, "body": body},
            "data": {str(key): str(value) for key, value in data.items()},
        }
    }
    try:
        response = requests.post(
            url,
            json=message,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10,
        )
    except requests.RequestException as error:
        raise PushDeliveryError(str(error)) from error

    if response.status_code == 404 or "UNREGISTERED" in response.text:
        raise PushDeliveryError(f"FCM rejected the token ({response.status_code})", stale=True)
    if response.status_code >= 400:
        raise PushDeliveryError(f"FCM returned {response.status_code}: {response.text[:200]}")


def _push_channel_platform(channel: str | None) -> str:
    """Exact platform for a push delivery event: Web Push only ever reaches a
    browser, FCM only the native Android app."""
    return "android" if channel == "fcm" else "web"


def _deliver_push_to_subscription(
    request: Request | None,
    subscription: dict[str, Any],
    title: str,
    body: str,
    data: dict[str, Any],
    trigger: str | None,
    topic: str,
) -> str:
    """Send to one device. Returns "delivered", "failed", "pruned" (dead
    subscription, removed) or "skipped" (not subscribed to this topic, or
    switched off for ignoring too many)."""
    channel = subscription.get("channel")
    owner = subscription["anonymousUserId"]
    platform = _push_channel_platform(channel)

    if topic not in _push_topics_of(subscription):
        return "skipped"

    if int(subscription.get(_unopened_attribute(topic), 0) or 0) >= PUSH_AUTO_SILENCE_AFTER:
        _remove_push_topic(subscription, topic)
        _track_duel_event(
            request, "push_topic_auto_silenced", {"channel": channel, "topic": topic},
            recipient_anonymous_user_id=owner, recipient_platform=platform,
        )
        return "skipped"

    try:
        if channel == "web_push":
            _send_web_push(subscription, title, body, data)
        elif channel == "fcm":
            _send_fcm(subscription, title, body, data)
        else:
            return "skipped"
    except PushDeliveryError as error:
        _track_duel_event(
            request, "push_delivery_failed",
            {"channel": channel, "stale": error.stale, "trigger": trigger or "unknown"},
            recipient_anonymous_user_id=owner, recipient_platform=platform,
        )
        if error.stale:
            push_subscriptions_table.delete_item(Key=_push_key(subscription))
            return "pruned"
        return "failed"
    except HTTPException:
        # Channel not configured (e.g. FCM before TASK-45 provisions real
        # credentials) - don't fail the caller's own request over a
        # notification that couldn't be attempted.
        logger.warning(f"Push channel '{channel}' is not configured; skipped one delivery")
        return "failed"

    _track_duel_event(
        request, "push_delivery_succeeded", {"channel": channel, "trigger": trigger or "unknown"},
        recipient_anonymous_user_id=owner, recipient_platform=platform,
    )
    _bump_push_unopened(subscription, topic)
    return "delivered"


def send_push_notification(
    request: Request | None,
    anonymous_user_id: str,
    title: str,
    body: str,
    data: dict[str, Any] | None = None,
    trigger: str | None = None,
    topic: str = "duel",
) -> dict[str, int]:
    """Send one transactional push to every device an identity has
    registered for `topic` (TASK-274 AC#3, TASK-375). Meant to be called
    directly from the endpoint that just produced the news worth notifying
    about (e.g. a Duel opponent answering, TASK-275/TASK-45) - there is
    deliberately no broadcast path here; the scheduled Daily push walks its own
    subscribers one by one. No-ops (delivered=0, no exception) for an identity
    with no matching subscriptions, since "nobody opted in" is the normal case,
    not an error.

    `trigger` names what caused the push (TASK-275), purely for analytics.
    Delivery events are attributed to the recipient, not to whoever's request
    happens to be running, so the dashboard can follow one identity from
    prompt to delivery to open.
    """
    data = data or {}
    response = push_subscriptions_table.query(
        KeyConditionExpression="anonymousUserId = :uid",
        ExpressionAttributeValues={":uid": anonymous_user_id},
    )

    delivered = 0
    failed = 0
    pruned = 0
    for subscription in response.get("Items", []):
        outcome = _deliver_push_to_subscription(request, subscription, title, body, data, trigger, topic)
        if outcome == "delivered":
            delivered += 1
        elif outcome == "failed":
            failed += 1
        elif outcome == "pruned":
            failed += 1
            pruned += 1

    return {"delivered": delivered, "failed": failed, "pruned": pruned}


DAILY_PUSH_COPY = {
    "en": {
        "verdict_title": "Yesterday's verdict is in",
        "majority": "You sided with the {pct}%. Today's case is waiting.",
        "minority": "You stood with the {pct}% minority. Today's case is waiting.",
        "split": "The room split 50/50 yesterday. Today's case is waiting.",
        "case_title": "Today's case is up",
        "case_body": "One dilemma, one choice. It's waiting.",
    },
    "it": {
        "verdict_title": "Il verdetto di ieri è arrivato",
        "majority": "Eri con il {pct}%. Il caso di oggi ti aspetta.",
        "minority": "Eri nella minoranza del {pct}%. Il caso di oggi ti aspetta.",
        "split": "Ieri la sala si è divisa 50/50. Il caso di oggi ti aspetta.",
        "case_title": "Il caso di oggi è online",
        "case_body": "Un dilemma, una scelta. Ti aspetta.",
    },
}


def _daily_push_message(language: str, verdict_pct: int | None) -> tuple[str, str]:
    """`verdict_pct` is the share of yesterday's voters who chose what this
    person chose, or None when there is nothing honest to say about it (they
    did not vote, or too few people did)."""
    copy = DAILY_PUSH_COPY.get(language, DAILY_PUSH_COPY["en"])
    if verdict_pct is None:
        return copy["case_title"], copy["case_body"]
    if verdict_pct == 50:
        return copy["verdict_title"], copy["split"]
    key = "majority" if verdict_pct > 50 else "minority"
    return copy["verdict_title"], copy[key].format(pct=verdict_pct)


def _push_local_hour(subscription: dict[str, Any], now_utc: datetime) -> int:
    """Hour of day on the subscriber's device, from the UTC offset it reported
    (UTC when it never did)."""
    offset = int(subscription.get("utcOffsetMinutes") or 0)
    return ((now_utc.hour * 60 + now_utc.minute + offset) // 60) % 24


def _run_daily_push_digest(now: datetime) -> dict[str, int]:
    """TASK-376: one push per Daily subscriber per Daily window.

    Runs hourly. A device is notified at the first run after the window opens
    (09:00 UTC) in which it is daytime locally, so a Rome user hears at about
    10:00 and a New York user at 09:00 their time, never at night. The window's
    day key is claimed on the row *before* sending, which makes a repeated or
    overlapping run harmless: at most one push per device per window, even if
    that means one transient failure is not retried.

    If the person voted in the previous window and enough others did too, the
    push carries the real verdict; otherwise it only says the new case is up.
    Someone who already voted in the current window is left alone.
    """
    window = _daily_moral_crime_window(now)
    day_key = window["dayKey"]
    previous_day_key = (window["releaseAt"] - timedelta(days=1)).date().isoformat()
    previous_results = _daily_moral_crime_results(previous_day_key)
    verdict_possible = previous_results["totalVotes"] >= DAILY_PUSH_MIN_VERDICT_VOTES
    votes_by_owner: dict[tuple[str, str], dict[str, Any] | None] = {}
    summary: Counter = Counter()

    scan_kwargs: dict[str, Any] = {
        "FilterExpression": "contains(topics, :daily)",
        "ExpressionAttributeValues": {":daily": "daily"},
    }
    while True:
        page = push_subscriptions_table.scan(**scan_kwargs)
        for subscription in page.get("Items", []):
            summary["subscriptions"] += 1
            if int(subscription.get("expirationTime") or 0) and int(subscription["expirationTime"]) < int(now.timestamp()):
                summary["expired"] += 1
                continue
            if subscription.get("lastDailyDayKey") == day_key:
                summary["alreadySent"] += 1
                continue
            if not DAILY_PUSH_EARLIEST_LOCAL_HOUR <= _push_local_hour(subscription, now) <= DAILY_PUSH_LATEST_LOCAL_HOUR:
                summary["outsideHours"] += 1
                continue

            try:
                push_subscriptions_table.update_item(
                    Key=_push_key(subscription),
                    UpdateExpression="SET lastDailyDayKey = :day",
                    ConditionExpression=(
                        "attribute_exists(anonymousUserId) AND "
                        "(attribute_not_exists(lastDailyDayKey) OR lastDailyDayKey <> :day)"
                    ),
                    ExpressionAttributeValues={":day": day_key},
                )
            except ClientError as error:
                if error.response.get("Error", {}).get("Code") != "ConditionalCheckFailedException":
                    raise
                summary["alreadySent"] += 1
                continue

            owner = subscription["anonymousUserId"]

            def vote_on(vote_day_key: str) -> dict[str, Any] | None:
                if (vote_day_key, owner) not in votes_by_owner:
                    votes_by_owner[(vote_day_key, owner)] = _daily_moral_crime_vote(vote_day_key, owner)
                return votes_by_owner[(vote_day_key, owner)]

            # Already playing today's case: telling them it is up would be noise.
            if vote_on(day_key):
                summary["alreadyPlayed"] += 1
                continue

            verdict_pct = None
            if verdict_possible:
                vote = vote_on(previous_day_key)
                if vote:
                    verdict_pct = int(
                        previous_results["firstPct"] if vote["choice"] == "first" else previous_results["secondPct"]
                    )

            title, body = _daily_push_message(str(subscription.get("language") or "en"), verdict_pct)
            outcome = _deliver_push_to_subscription(
                None, subscription, title, body,
                {
                    "url": "/daily?utm_source=push&utm_medium=notification&utm_campaign=daily_digest",
                    "tag": "daily",
                },
                "daily_digest",
                "daily",
            )
            summary[outcome] += 1
        last_key = page.get("LastEvaluatedKey")
        if not last_key:
            break
        scan_kwargs["ExclusiveStartKey"] = last_key

    return dict(summary)


def push_digest_handler(_event, _context):
    """Hourly entry point for the Daily push (TASK-376). EventBridge Scheduler
    invokes this directly - it is not served through API Gateway."""
    result = _run_daily_push_digest(datetime.now(timezone.utc))
    logger.info("Daily push digest finished: %s", result)
    return result


def _push_identifier(channel: str, endpoint: str | None, fcm_token: str | None) -> str | None:
    return endpoint if channel == "web_push" else fcm_token


def _client_language(request: Request) -> str:
    language = (request.headers.get("X-Client-Language") or "").strip().lower()
    return language if language.isalpha() and len(language) <= 10 else "en"


@app.post("/push/subscribe")
async def subscribe_to_push(subscribe_request: PushSubscribeRequest, request: Request):
    """Register (or refresh) one device's push registration for a topic
    (TASK-274, TASK-375). Anonymous-first like every other endpoint; TASK-275
    (web) and TASK-45 (native Android) are the actual callers - this only
    stores where a future notification should be sent. Subscribing again,
    with the same or another topic, adds to what the device already follows."""
    anonymous_user_id = require_anonymous_user_id(request)

    if subscribe_request.channel == "web_push":
        if not subscribe_request.endpoint or not subscribe_request.p256dh or not subscribe_request.auth:
            raise HTTPException(status_code=400, detail="web_push requires endpoint, p256dh and auth")
    elif not subscribe_request.fcmToken:
        raise HTTPException(status_code=400, detail="fcm requires fcmToken")
    identifier = _push_identifier(
        subscribe_request.channel, subscribe_request.endpoint, subscribe_request.fcmToken
    )

    key = {"anonymousUserId": anonymous_user_id, "subscriptionId": _push_subscription_id(identifier)}
    topic = subscribe_request.topic
    existing = push_subscriptions_table.get_item(Key=key).get("Item")
    topics_to_add = {topic}
    if existing is not None and not existing.get("topics"):
        # A row from before topics existed already meant "Duel"; adding a
        # topic must not silently drop that.
        topics_to_add |= PUSH_LEGACY_TOPICS

    now_ms = int(time.time() * 1000)
    attributes: dict[str, Any] = {
        "channel": subscribe_request.channel,
        "lastSeenAt": now_ms,
        "expirationTime": int(time.time()) + PUSH_SUBSCRIPTION_TTL_SECONDS,
        "language": _client_language(request),
        # A fresh opt-in starts with a clean slate after an auto-silence.
        _unopened_attribute(topic): 0,
    }
    if subscribe_request.utcOffsetMinutes is not None:
        attributes["utcOffsetMinutes"] = subscribe_request.utcOffsetMinutes
    if subscribe_request.channel == "web_push":
        attributes["endpoint"] = subscribe_request.endpoint
        attributes["p256dh"] = subscribe_request.p256dh
        attributes["authSecret"] = subscribe_request.auth
    else:
        attributes["fcmToken"] = subscribe_request.fcmToken

    names = {f"#a{index}": name for index, name in enumerate(attributes)}
    values = {f":a{index}": value for index, value in enumerate(attributes.values())}
    assignments = [f"#a{index} = :a{index}" for index in range(len(attributes))]
    push_subscriptions_table.update_item(
        Key=key,
        UpdateExpression=(
            "SET " + ", ".join(assignments) + ", #createdAt = if_not_exists(#createdAt, :createdAt) "
            "ADD #topics :topics"
        ),
        ExpressionAttributeNames={**names, "#createdAt": "createdAt", "#topics": "topics"},
        ExpressionAttributeValues={**values, ":createdAt": now_ms, ":topics": topics_to_add},
    )
    _track_duel_event(request, "push_subscribed", {"channel": subscribe_request.channel, "topic": topic})
    return {
        "subscribed": True,
        "channel": subscribe_request.channel,
        "topics": sorted(topics_to_add | (_push_topics_of(existing) if existing is not None else set())),
    }


@app.post("/push/unsubscribe")
async def unsubscribe_from_push(unsubscribe_request: PushUnsubscribeRequest, request: Request):
    """Remove a topic from one device's registration, or the whole
    registration when no topic is given (TASK-274, TASK-375). Idempotent:
    removing something already absent is not an error. The row is deleted once
    its last topic goes, and `topics` tells the browser whether anything is
    left (it only drops its own push subscription when nothing is)."""
    anonymous_user_id = require_anonymous_user_id(request)

    identifier = _push_identifier(
        unsubscribe_request.channel, unsubscribe_request.endpoint, unsubscribe_request.fcmToken
    )
    if not identifier:
        raise HTTPException(status_code=400, detail="endpoint (web_push) or fcmToken (fcm) is required")

    key = {"anonymousUserId": anonymous_user_id, "subscriptionId": _push_subscription_id(identifier)}
    remaining: set[str] = set()
    if unsubscribe_request.topic is None:
        push_subscriptions_table.delete_item(Key=key)
    else:
        existing = push_subscriptions_table.get_item(Key=key).get("Item")
        if existing is not None:
            remaining = _remove_push_topic(existing, unsubscribe_request.topic)

    _track_duel_event(request, "push_unsubscribed", {
        "channel": unsubscribe_request.channel, "topic": unsubscribe_request.topic or "all",
    })
    return {"subscribed": bool(remaining), "topics": sorted(remaining)}


@app.post("/push/status")
async def get_push_status(status_request: PushStatusRequest, request: Request):
    """Which topics this browser/device follows (TASK-375), so the settings
    row and the prompts can show the truth instead of guessing from the
    browser's own subscription. Also refreshes the device's UTC offset, which
    drifts by an hour twice a year."""
    anonymous_user_id = require_anonymous_user_id(request)
    identifier = _push_identifier(status_request.channel, status_request.endpoint, status_request.fcmToken)
    if not identifier:
        raise HTTPException(status_code=400, detail="endpoint (web_push) or fcmToken (fcm) is required")

    item = push_subscriptions_table.get_item(Key={
        "anonymousUserId": anonymous_user_id,
        "subscriptionId": _push_subscription_id(identifier),
    }).get("Item")
    if item is None:
        return {"topics": []}

    offset = status_request.utcOffsetMinutes
    if offset is not None and item.get("utcOffsetMinutes") != offset:
        _update_existing_push_subscription(
            item,
            UpdateExpression="SET utcOffsetMinutes = :offset",
            ExpressionAttributeValues={":offset": offset},
        )
    return {"topics": sorted(_push_topics_of(item))}


@app.post("/push/opened")
async def push_notification_opened(opened_request: PushOpenedRequest, request: Request):
    """The person followed a notification (or otherwise engaged with its
    topic): forget the ones they ignored, so auto-silence only counts a streak
    of real indifference (TASK-375). The campaign is the utm_campaign the
    notification's link carried; an unknown one is simply ignored."""
    anonymous_user_id = require_anonymous_user_id(request)
    topic = PUSH_TRIGGER_TOPICS.get(opened_request.campaign)
    if topic is None:
        return {"reset": 0}
    return {"reset": _reset_push_unopened(anonymous_user_id, topic)}


@app.post("/gamebook-waitlist")
async def join_gamebook_waitlist(waitlist_request: GamebookWaitlistRequest, request: Request):
    """Record one Early Bird signup for the physical gamebook demand-validation
    smoke test on ResultsScreen (TASK-281). Anonymous-first like every other
    endpoint; overwriting an existing email is intentional (idempotent
    resubmission), not an error - the same put_item shape as
    subscribe_to_push above."""
    anonymous_user_id = require_anonymous_user_id(request)
    email = waitlist_request.email.strip().lower()

    gamebook_waitlist_table.put_item(Item={
        "email": email,
        "anonymousUserId": anonymous_user_id,
        "createdAt": int(time.time() * 1000),
    })
    _track_duel_event(request, "gamebook_waitlist_signup", {})
    return {"subscribed": True}


@app.get("/push/vapid-public-key")
async def get_push_vapid_public_key():
    """The public half of the VAPID keypair, for the browser's
    pushManager.subscribe({applicationServerKey}) call (TASK-275). Not
    identity-scoped - a single global constant, safe to expose to anyone,
    same as any other public key."""
    return {"key": get_vapid_public_key()}


@app.get("/health")
async def health_check():
    """
    Comprehensive health check endpoint
    Verifies connectivity to critical dependencies
    """
    health_status = {
        "status": "healthy",
        "timestamp": int(time.time()),
        "checks": {}
    }

    # TASK-246: /health is public and unauthenticated, so a dependency
    # failure must never put the real exception text (which can name
    # specific AWS resources/IAM permissions) in the response body - the
    # real message is logged server-side only, where it stays useful for
    # debugging without being handed to whoever is polling the endpoint.

    # Check DynamoDB connectivity
    try:
        table.meta.client.describe_table(TableName=DYNAMODB_TABLE)
        health_status["checks"]["dynamodb_dilemmas"] = "ok"
    except Exception:
        logger.warning("Health check failed: dynamodb_dilemmas", exc_info=True)
        health_status["checks"]["dynamodb_dilemmas"] = "error"
        health_status["status"] = "unhealthy"

    # Check Analytics Table connectivity
    try:
        analytics_table.meta.client.describe_table(TableName=ANALYTICS_TABLE)
        health_status["checks"]["dynamodb_analytics"] = "ok"
    except Exception:
        logger.warning("Health check failed: dynamodb_analytics", exc_info=True)
        health_status["checks"]["dynamodb_analytics"] = "error"
        health_status["status"] = "degraded"

    # Check idempotent product event table connectivity
    try:
        product_events_table.meta.client.describe_table(TableName=PRODUCT_EVENTS_TABLE)
        health_status["checks"]["dynamodb_product_events"] = "ok"
    except Exception:
        logger.warning("Health check failed: dynamodb_product_events", exc_info=True)
        health_status["checks"]["dynamodb_product_events"] = "error"
        health_status["status"] = "degraded"

    # Daily participation is a retention feature, not a prerequisite for the
    # core Evaluation/Duel loop, so an outage is reported as degraded rather
    # than making the whole API unhealthy.
    try:
        daily_moral_crime_votes_table.meta.client.describe_table(
            TableName=DAILY_MORAL_CRIME_VOTES_TABLE,
        )
        health_status["checks"]["dynamodb_daily_moral_crime"] = "ok"
    except Exception:
        logger.warning("Health check failed: dynamodb_daily_moral_crime", exc_info=True)
        health_status["checks"]["dynamodb_daily_moral_crime"] = "error"
        health_status["status"] = "degraded"

    # Check SSM Parameter Store connectivity
    try:
        ssm_client.get_parameter(Name=GROQ_API_KEY_SSM_NAME, WithDecryption=True)
        health_status["checks"]["ssm_parameter"] = "ok"
    except Exception:
        logger.warning("Health check failed: ssm_parameter", exc_info=True)
        health_status["checks"]["ssm_parameter"] = "error"
        health_status["status"] = "degraded"

    # Set appropriate HTTP status code
    status_code = 200 if health_status["status"] == "healthy" else 503

    return JSONResponse(content=health_status, status_code=status_code)

@app.post("/analytics/events", status_code=202)
async def ingest_analytics_events(batch: AnalyticsBatchRequest, request: Request):
    """Store a bounded batch of privacy-safe, idempotent product events."""
    header_anonymous_id = request.headers.get("X-Anonymous-User-Id")

    if header_anonymous_id and any(
        event.anonymousUserId != header_anonymous_id for event in batch.events
    ):
        raise HTTPException(status_code=400, detail="Anonymous identity mismatch")

    expiration_time = int(time.time()) + ANALYTICS_RAW_RETENTION_SECONDS
    user_agent = request.headers.get("User-Agent", "")[:200]
    network_fingerprint = _network_fingerprint(request.client.host if request.client else None)

    try:
        # eventId is the table key, so retries overwrite the same item instead of
        # inflating funnel counts. batch_writer also retries unprocessed writes.
        # TASK-300.1/300.2/ADR-137: increments (both scalar counters and
        # identity Sets) are grouped by day and applied after the raw writes
        # succeed, one UpdateItem per distinct day the batch touches (almost
        # always exactly one) rather than one per event. TASK-366: the key is
        # the day's shard for the event's identity, which is still one key
        # per batch-day because a client batch carries a single identity.
        day_increments: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        day_set_increments: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        with product_events_table.batch_writer(overwrite_by_pkeys=["eventId"]) as writer:
            for event in batch.events:
                item = {
                    "eventId": event.eventId,
                    "actionType": event.eventName,
                    "occurredAt": event.occurredAt,
                    "anonymousUserId": event.anonymousUserId,
                    "sessionId": event.sessionId,
                    "schemaVersion": event.schemaVersion,
                    "platform": event.platform,
                    "appVersion": event.appVersion,
                    "language": event.language.lower(),
                    "timeZone": event.timeZone,
                    "expirationTime": expiration_time,
                    "properties": json.dumps(event.properties, separators=(",", ":")),
                    # TASK-300.3/ADR-137: sparse GSI hash key for the
                    # bounded-recent Query abuseMonitoring/recentEvents use.
                    "dayKey": _analytics_day_key(event.occurredAt),
                }
                if not event.timeZone:
                    item.pop("timeZone")
                if event.installId:
                    item["installId"] = event.installId
                if event.referrer:
                    item["referrer"] = event.referrer
                if event.utm:
                    item["utm"] = json.dumps(event.utm, separators=(",", ":"))
                if user_agent:
                    item["userAgent"] = user_agent
                if network_fingerprint:
                    item["networkFingerprint"] = network_fingerprint
                writer.put_item(Item=item)

                normalized_event = normalize_analytics_event(item, "product")
                day_key = _analytics_aggregate_key(
                    _analytics_day_key(normalized_event["occurredAt"]), normalized_event["identity"]
                )
                for attribute_name, delta in _scalar_aggregate_increments(normalized_event).items():
                    day_increments[day_key][attribute_name] += delta
                for attribute_name, identities in _set_aggregate_increments(normalized_event).items():
                    day_set_increments[day_key][attribute_name] |= identities

        for day_key in set(day_increments) | set(day_set_increments):
            _apply_daily_aggregate_increments(
                day_key,
                dict(day_increments.get(day_key, {})),
                dict(day_set_increments.get(day_key, {})),
                expiration_time,
            )

        return {"accepted": len(batch.events)}
    except Exception as e:
        logger.error(f"Failed to ingest analytics batch: {e!s}")
        raise HTTPException(status_code=503, detail="Analytics ingestion unavailable")

def infer_platform(user_agent: str) -> str:
    """Best-effort source for historical rows that predate explicit platform data."""
    normalized = (user_agent or "").lower()
    if not normalized:
        return "unknown"
    if "android" in normalized and ("; wv" in normalized or "capacitor" in normalized):
        return "android"
    # Android/iOS browsers still belong to the web product surface.
    return "web"


KNOWN_AUTOMATION_SIGNATURES = (
    "bot",
    "spider",
    "crawler",
    "curl/",
    "wget/",
    "python-requests",
    "aiohttp",
    "httpx/",
    "headlesschrome",
    "phantomjs",
    "selenium",
    "playwright",
    "puppeteer",
)


def _has_known_automation_signature(user_agent: str) -> bool:
    normalized = (user_agent or "").lower()
    return any(signature in normalized for signature in KNOWN_AUTOMATION_SIGNATURES)

def _parse_event_properties(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return {}
    if not isinstance(value, dict):
        return {}
    # The dashboard intentionally excludes nested values and identifiers that may
    # accidentally contain personal data. The raw rows remain in DynamoDB.
    safe_properties = {}
    blocked_tokens = {"email", "phone", "name", "address", "token", "secret", "password", "ip"}
    blocked_keys = {"dilemma_text", "answer_text", "ip_address", "hashed_ip", "user_agent"}
    for key, property_value in value.items():
        normalized_key = str(key).lower()
        if normalized_key in blocked_keys or set(normalized_key.split("_")).intersection(blocked_tokens):
            continue
        if isinstance(property_value, (str, int, float, bool)) or property_value is None:
            safe_properties[str(key)[:64]] = (
                property_value[:160] if isinstance(property_value, str) else property_value
            )
    return safe_properties

# TASK-33/41: the `utm` field has been written to DynamoDB (AnalyticsEvent.utm,
# already restricted to the five standard keys and validated against
# _ATTRIBUTION_VALUE_PATTERN at ingest) since UTM capture was first added for
# Daily Moral Crime's "Ask the Audience" share, but nothing ever read it back
# out for the dashboard - discovered while building TASK-41's per-channel
# viral coefficient. Only utm_source is surfaced today (the one TASK-41
# needs); the parser stays generic so a future consumer of
# utm_medium/campaign/content/term does not need another pass over the data.
_ALLOWED_UTM_KEYS = {"utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term"}


def _parse_utm(value: Any) -> dict[str, str]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return {}
    if not isinstance(value, dict):
        return {}
    return {
        key: str(item)[:120]
        for key, item in value.items()
        if key in _ALLOWED_UTM_KEYS and isinstance(item, str) and item
    }

def normalize_analytics_event(item: dict[str, Any], source: str) -> dict[str, Any]:
    """Normalize both DynamoDB event generations into one dashboard contract."""
    is_product_event = source == "product"
    occurred_at = int(item.get("occurredAt" if is_product_event else "timestamp", 0) or 0)
    stored_platform = str(item.get("platform", "unknown")).lower()
    if stored_platform in {"web", "android", "ios"}:
        platform = stored_platform
        platform_resolution = "exact"
    elif is_product_event:
        platform = "unknown"
        platform_resolution = "unknown"
    else:
        platform = infer_platform(str(item.get("userAgent", "")))
        platform_resolution = "inferred" if platform != "unknown" else "unknown"

    session_id = str(item.get("sessionId", "unknown"))
    anonymous_user_id = str(item.get("anonymousUserId", ""))
    time_zone = _normalize_time_zone(str(item.get("timeZone", ""))) or "unknown"
    identity = anonymous_user_id or f"legacy-session:{session_id}"
    network_fingerprint = str(item.get("networkFingerprint", ""))
    legacy_network_hash = str(item.get("hashedIp", ""))
    if network_fingerprint:
        risk_identity = f"network:{network_fingerprint}"
        risk_identity_source = "network"
    elif legacy_network_hash:
        risk_identity = f"legacy-network:{legacy_network_hash}"
        risk_identity_source = "legacy_network"
    elif anonymous_user_id:
        risk_identity = f"anonymous:{anonymous_user_id}"
        risk_identity_source = "anonymous"
    else:
        risk_identity = f"session:{session_id}"
        risk_identity_source = "session"

    return {
        "source": source,
        "serverInitiated": str(item.get("actionType", "unknown")) in PUSH_SERVER_EVENTS,
        "eventName": str(item.get("actionType", "unknown")),
        "occurredAt": occurred_at,
        "anonymousUserId": anonymous_user_id,
        "sessionId": session_id,
        "identity": identity,
        "riskIdentity": risk_identity,
        "riskIdentitySource": risk_identity_source,
        "knownAutomationSignature": _has_known_automation_signature(
            str(item.get("userAgent", ""))
        ),
        "platform": platform,
        "platformResolution": platform_resolution,
        "language": str(item.get("language", "unknown")).lower(),
        "timeZone": time_zone,
        "appVersion": str(item.get("appVersion", "unknown")),
        "properties": _parse_event_properties(
            item.get("properties") if is_product_event else item.get("actionData")
        ),
        "utm": _parse_utm(item.get("utm")),
    }


# TASK-300.1/ADR-137: write-time aggregation for /admin/analytics/overview's
# purely-additive metrics ("category A" - no per-identity dedup needed), so
# that dashboard no longer has to Scan the full history of user_analytics/
# product_events for these fields. One DynamoDB item per UTC calendar day in
# analytics_daily_aggregates_table (hash key `dayKey` only), holding a wide
# set of dynamically-named counter attributes incremented via a single
# UpdateItem ADD per write (one per event for the legacy path, one per
# distinct day per ingest batch for the product path - never one call per
# metric, to keep this non-blocking for gameplay-adjacent endpoints).
#
# Attribute names are built as "<namespace>__<platform>__<escaped value...>".
# Every dynamic value segment is escaped first (every "_" becomes "_-") so
# the "__" delimiter can never appear inside a segment - splitting on "__" at
# read time is therefore always unambiguous, even if a value itself happens
# to contain an underscore (or, pathologically, a double one).
def _escape_analytics_aggregate_segment(value: str) -> str:
    return value.replace("_", "_-")


def _unescape_analytics_aggregate_segment(value: str) -> str:
    return value.replace("_-", "_")


# Defensive cap on each dynamic segment fed into an aggregate attribute name.
# Existing ingest validation already bounds these (AnalyticsEvent.eventName
# <=64 chars, _parse_event_properties string values <=160 chars), but this
# new table has no reason to inherit a bigger blast radius than that.
_ANALYTICS_AGGREGATE_SEGMENT_MAX_LENGTH = 80


def _analytics_day_key(occurred_at_ms: int) -> str:
    return datetime.fromtimestamp(occurred_at_ms / 1000, tz=timezone.utc).date().isoformat()


# TASK-366: every write for a UTC day used to land on one wide item, and
# DynamoDB bills an UpdateItem by the item's full size after the write (in
# 1KB WCU steps), not by the delta - so each event cost as many WCU as the
# day's aggregate was KB (13-29KB measured in September 2026), and the item
# would reach DynamoDB's 400KB item cap at roughly 900 daily identities,
# after which every aggregate write for that day fails. Each event now goes
# to one of ANALYTICS_AGGREGATE_SHARD_COUNT shard items for its day, chosen
# by a stable hash of the event's identity: still one UpdateItem per event
# (or per batch), on an item roughly 1/N the size. Hashing by identity
# rather than at random keeps each identity's Set memberships in a single
# shard, so shards never store the same member twice. The unsharded
# `dayKey` item is still read - it holds history written before this change
# and the backfill script's full-day recomputes - and
# _read_analytics_daily_aggregates merges it with the shards, so every
# parser downstream still sees exactly one item per day.
ANALYTICS_AGGREGATE_SHARD_COUNT = 16


def _analytics_aggregate_key(day_key: str, identity: str) -> str:
    digest = hashlib.sha256(identity.encode("utf-8")).digest()
    shard = int.from_bytes(digest[:4], "big") % ANALYTICS_AGGREGATE_SHARD_COUNT
    return f"{day_key}#{shard:02d}"


def _analytics_aggregate_shard_keys(day_key: str) -> list[str]:
    return [f"{day_key}#{shard:02d}" for shard in range(ANALYTICS_AGGREGATE_SHARD_COUNT)]


def _duel_guest_number(properties: dict[str, Any]) -> int | None:
    """A guest's position on a Duel link (TASK-391). The value is sent by the
    client, so anything that is not a possible position is ignored."""
    value = properties.get("guest_number")
    if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= GROUP_DUEL_MAX_GUESTS:
        return value
    return None


def _scalar_aggregate_increments(event: dict[str, Any]) -> dict[str, int]:
    """Attribute-name -> +1 deltas for one already-normalized event (i.e. the
    output of normalize_analytics_event) - operating on that shared shape,
    rather than re-deriving platform/language/timeZone/appVersion resolution
    from scratch, guarantees the write path can never disagree with the
    read-time Scan-based computation it is meant to replace."""
    platform = event["platform"]
    properties = event["properties"]
    event_name = event["eventName"]
    increments: dict[str, int] = defaultdict(int)

    def add(namespace: str, *value_parts: str) -> None:
        segments = [namespace, platform] + [
            _escape_analytics_aggregate_segment(str(part)[:_ANALYTICS_AGGREGATE_SEGMENT_MAX_LENGTH])
            for part in value_parts
        ]
        increments["__".join(segments)] += 1

    add("event", event_name)
    add("source", event["source"])
    add("platform")
    add("platformDetail", "total")
    add("platformDetail", event["platformResolution"])
    add("language", event["language"])
    add("timeZone", event["timeZone"])
    add("appVersion", event["appVersion"])
    if event["anonymousUserId"]:
        # TASK-300.5/ADR-137: dataQuality.anonymousIdentityCoveragePct needs
        # a plain event count (not distinct identities - that is
        # activeIdentity's job below, category B), purely additive.
        add("hasAnonymousId")

    dilemma_id = properties.get("dilemma_id")
    if dilemma_id:
        add("dilemma", dilemma_id)

    if event_name == "mode_selected":
        mode = properties.get("mode")
        add("modeSelected", mode if mode is not None else "unknown")
    elif event_name == "share_clicked":
        add(
            "shareClicked",
            properties.get("channel") or "unknown",
            properties.get("object_type") or "unknown",
        )
    elif event_name == "auth_prompt_shown":
        add("authPromptShown", properties.get("surface") or "unknown")
    elif event_name == "auth_prompt_clicked":
        add("authPromptClicked", properties.get("surface") or "unknown")
    elif event_name == "challenge_share_ready":
        # TASK-300.2/ADR-137: creative-variant "attempts" (build_creative_
        # variant_breakdown) is purely additive - counted here, alongside the
        # other category-A dimensions, rather than needing its own identity
        # Set the way the matching "completions" side does below.
        add("challengeShareReadyVariant", properties.get("variant") or "unknown")
    elif event_name == "challenge_joined_client" and _duel_guest_number(properties):
        # TASK-391: "how many links reached a 2nd, 3rd... guest".
        add("duelGuestNumber", _duel_guest_number(properties))

    return dict(increments)


# TASK-300.2/ADR-137 category B: every dimension below needs per-identity
# dedup or a cross-event-type identity join, so it is tracked as a DynamoDB
# String Set (idempotent ADD - the same identity added twice, even across
# retried requests, is still counted once) instead of a scalar counter.
def _set_aggregate_increments(event: dict[str, Any]) -> dict[str, set[str]]:
    """Attribute-name -> identity-Set deltas for one already-normalized event.
    Like _scalar_aggregate_increments, this operates on
    normalize_analytics_event's own output so the write and read paths can
    never disagree, and reuses the exact same stage/event-name registries
    (GENERIC_FUNNEL_STAGES, DAILY_MORAL_CRIME_ANALYTICS_STAGES,
    PARTY_ROOM_ANALYTICS_STAGES, PARTY_ROOM_HOST_ACTION_EVENTS,
    MORAL_DUEL_ANALYTICS_STAGES, PUSH_ANALYTICS_STAGES, PUSH_ACTION_EVENTS,
    COPY_EXPERIMENTS) the Scan-derived builders
    use, so the two can never drift apart on which events count toward which
    stage."""
    platform = event["platform"]
    identity = event["identity"]
    event_name = event["eventName"]
    properties = event["properties"]
    utm = event["utm"]
    increments: dict[str, set[str]] = defaultdict(set)

    def add_to_set(namespace: str, *value_parts: str, member: str = identity) -> None:
        segments = [namespace, platform] + [
            _escape_analytics_aggregate_segment(str(part)[:_ANALYTICS_AGGREGATE_SEGMENT_MAX_LENGTH])
            for part in value_parts
        ]
        increments["__".join(segments)].add(member)

    # Retention (build_retention_cohorts): every event counts toward "this
    # identity was active on this UTC day", regardless of which event it is -
    # except a push the server sent them, which is not them doing anything.
    if not event["serverInitiated"]:
        add_to_set("activeIdentity")

    # TASK-300.5/ADR-137: summary.uniqueSessions/daily.sessions need
    # distinct sessionId per day, a different dimension from identity -
    # "unknown" is the fallback extract_session_id never actually produces
    # server-side, but normalize_analytics_event's own default for a raw
    # row missing the field entirely, so it is excluded the same way the
    # Scan-derived path already excludes it.
    if event["sessionId"] != "unknown" and not event["serverInitiated"]:
        add_to_set("activeSession", member=event["sessionId"])

    for stage_key, event_names in GENERIC_FUNNEL_STAGES:
        if event_name in event_names:
            add_to_set("funnelStage", stage_key)

    for stage_key, mapped_event_name in DAILY_MORAL_CRIME_ANALYTICS_STAGES:
        if event_name == mapped_event_name:
            add_to_set("dailyStage", stage_key)

    for stage_key, mapped_event_name in PARTY_ROOM_ANALYTICS_STAGES:
        if event_name == mapped_event_name:
            add_to_set("partyStage", stage_key)

    for action_key, mapped_event_name in PARTY_ROOM_HOST_ACTION_EVENTS:
        if event_name == mapped_event_name:
            add_to_set("partyHostAction", action_key)

    for stage_key, mapped_event_name in MORAL_DUEL_ANALYTICS_STAGES:
        if event_name == mapped_event_name:
            add_to_set("duelStage", stage_key)

    for stage_key, mapped_event_name in PUSH_ANALYTICS_STAGES:
        if event_name == mapped_event_name:
            add_to_set("pushStage", stage_key)

    for action_key, mapped_event_name in PUSH_ACTION_EVENTS:
        if event_name == mapped_event_name:
            add_to_set("pushAction", action_key)

    # TASK-375: delivered/opened per notification type, so the dashboard can
    # say which kind of push works instead of one blended rate.
    if event_name == "push_delivery_succeeded":
        add_to_set("pushTrigger", properties.get("trigger") or "unknown", "delivered")
    elif event_name == "push_notification_opened":
        add_to_set("pushTrigger", properties.get("trigger") or "unknown", "opened")

    if event_name == "challenge_completed_client":
        # build_viral_coefficient / build_creative_variant_breakdown: the
        # *recipient's* completion, joined back to the sharer's channel/
        # variant purely via the anonymous UTM tag their link carried - the
        # same non-identifying join TASK-33/41 already established.
        add_to_set("viralCompletion", utm.get("utm_source") or "untagged")
        add_to_set("variantCompletion", utm.get("utm_content") or "untagged")

    for experiment_name, (exposure_event, conversion_event) in COPY_EXPERIMENTS.items():
        if event_name == exposure_event:
            variant = properties.get("variant") or "unknown"
            add_to_set("experimentExposure", experiment_name, variant)
        if event_name == conversion_event:
            add_to_set("experimentConversion", experiment_name)

    return dict(increments)


def _apply_daily_aggregate_increments(
    aggregate_key: str,
    numeric_increments: dict[str, int],
    set_increments: dict[str, set[str]],
    expiration_time: int,
) -> None:
    """`aggregate_key` is the item's `dayKey` value - normally a shard key
    from _analytics_aggregate_key (TASK-366), never a bare day.

    Best-effort: mirrors the existing 'never fail the request if analytics
    tracking fails' posture (track_analytics_event's own try/except, and the
    reason this function - not its caller - swallows the error) so a
    dashboard-only write can never turn a successful event/ingest write into
    a client-visible failure. Combines both TASK-300.1's scalar counters and
    TASK-300.2's identity Sets into one UpdateItem call per event/batch-day -
    never two - since DynamoDB's ADD action already applies arithmetic
    addition to a Number attribute and set-union to a Set attribute within
    the same expression, as long as each attribute name is used as only one
    of the two (true here: every namespace below is exclusively numeric or
    exclusively a Set, never both)."""
    if not numeric_increments and not set_increments:
        return
    try:
        update_parts = ["SET expirationTime = :expiration_time"]
        expression_attribute_names: dict[str, str] = {}
        expression_attribute_values: dict[str, Any] = {":expiration_time": expiration_time}
        index = 0
        for attribute_name, delta in numeric_increments.items():
            name_placeholder = f"#a{index}"
            value_placeholder = f":v{index}"
            expression_attribute_names[name_placeholder] = attribute_name
            expression_attribute_values[value_placeholder] = delta
            update_parts.append(f"{name_placeholder} {value_placeholder}")
            index += 1
        for attribute_name, identities in set_increments.items():
            if not identities:
                continue
            name_placeholder = f"#a{index}"
            value_placeholder = f":v{index}"
            expression_attribute_names[name_placeholder] = attribute_name
            expression_attribute_values[value_placeholder] = identities
            update_parts.append(f"{name_placeholder} {value_placeholder}")
            index += 1
        if len(update_parts) == 1:
            return
        analytics_daily_aggregates_table.update_item(
            Key={"dayKey": aggregate_key},
            UpdateExpression=update_parts[0] + " ADD " + ", ".join(update_parts[1:]),
            ExpressionAttributeNames=expression_attribute_names,
            ExpressionAttributeValues=expression_attribute_values,
        )
    except Exception as error:
        logger.error(f"Failed to update analytics daily aggregate for {aggregate_key}: {error!s}")

def _scan_all_rows(dynamodb_table) -> list[dict[str, Any]]:
    rows = []
    scan_kwargs = {}
    while True:
        response = dynamodb_table.scan(**scan_kwargs)
        rows.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        scan_kwargs["ExclusiveStartKey"] = last_key
    return rows


# TASK-300.3/ADR-137 category C: abuseMonitoring and recentEvents need raw
# event rows verbatim (per-identity minute-level sequence for the former,
# the newest 60 events with their properties for the latter) and cannot be
# pre-aggregated without losing the reason either exists - but neither needs
# the full `days` window (up to 90) the rest of the dashboard supports, only
# a short, fixed, recent one. RECENT_ACTIVITY_WINDOW_HOURS is that window,
# read via a date-bounded Query (never a Scan) against each raw table's
# sparse `DayIndex` GSI (hash `dayKey`, range `timestamp`/`occurredAt`) -
# `dayKey` is written by track_analytics_event/ingest_analytics_events
# (reusing _analytics_day_key) starting with this task, so a row written
# before this deploy has no `dayKey` and is simply absent from the index;
# that self-heals within RECENT_ACTIVITY_WINDOW_HOURS as fresh rows
# accumulate, and never affects the raw row itself, its TTL, or export/
# deletion (which key off other attributes entirely).
RECENT_ACTIVITY_WINDOW_HOURS = 48


def _recent_activity_day_keys(now_ms: int) -> list[str]:
    window_start_ms = now_ms - RECENT_ACTIVITY_WINDOW_HOURS * 60 * 60 * 1000
    start_date = datetime.fromtimestamp(window_start_ms / 1000, tz=timezone.utc).date()
    end_date = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).date()
    day_keys = []
    current = start_date
    while current <= end_date:
        day_keys.append(current.isoformat())
        current += timedelta(days=1)
    return day_keys


def _query_recent_rows(
    dynamodb_table,
    gsi_name: str,
    sort_key_name: str,
    day_keys: list[str],
    cutoff_ms: int,
    now_ms: int,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for day_key in day_keys:
        query_kwargs: dict[str, Any] = {
            "IndexName": gsi_name,
            "KeyConditionExpression": (
                Key("dayKey").eq(day_key) & Key(sort_key_name).between(cutoff_ms, now_ms)
            ),
        }
        while True:
            response = dynamodb_table.query(**query_kwargs)
            rows.extend(response.get("Items", []))
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            query_kwargs["ExclusiveStartKey"] = last_key
    return rows


def _read_recent_activity_rows(now_ms: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Returns (legacy_rows, product_rows) for just RECENT_ACTIVITY_WINDOW_HOURS,
    for abuseMonitoring/recentEvents - see the constant's own comment."""
    cutoff_ms = now_ms - RECENT_ACTIVITY_WINDOW_HOURS * 60 * 60 * 1000
    day_keys = _recent_activity_day_keys(now_ms)
    legacy_rows = _query_recent_rows(analytics_table, "DayIndex", "timestamp", day_keys, cutoff_ms, now_ms)
    try:
        product_rows = _query_recent_rows(
            product_events_table, "DayIndex", "occurredAt", day_keys, cutoff_ms, now_ms
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ResourceNotFoundException":
            raise
        product_rows = []
    return legacy_rows, product_rows


# TASK-300.1/ADR-137: fetch every requested day's write-time aggregate item in
# as few round trips as possible (BatchGetItem, up to 100 keys per call) -
# O(days requested), never O(entire table history) like _scan_all_rows above.
# A day with no aggregate item yet (no traffic that day, or history from
# before this table existed and not yet backfilled by TASK-300.4) is simply
# absent from the result; callers treat that the same as all-zero.
# TASK-366: each day is now its unsharded item plus
# ANALYTICS_AGGREGATE_SHARD_COUNT shard items, so a 90-day window is ~1,500
# keys (~16 BatchGetItem calls); these extra rounds only bound the retries
# for UnprocessedKeys on top of that.
_ANALYTICS_AGGREGATE_BATCH_GET_RETRY_ROUNDS = 5


def _merge_analytics_aggregate_shards(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fold each day's unsharded item and shard items (TASK-366) back into
    one item per day, keyed by the bare day: counters are summed, identity
    Sets unioned, and expirationTime kept at its latest value."""
    merged: dict[str, dict[str, Any]] = {}
    for item in items:
        day_key = str(item.get("dayKey", "")).split("#", 1)[0]
        target = merged.setdefault(day_key, {"dayKey": day_key})
        for attribute_name, value in item.items():
            if attribute_name == "dayKey":
                continue
            if attribute_name == "expirationTime":
                target[attribute_name] = max(target.get(attribute_name, 0), value)
            elif isinstance(value, set):
                target[attribute_name] = target.get(attribute_name, set()) | value
            elif isinstance(value, (int, Decimal)):
                target[attribute_name] = target.get(attribute_name, 0) + value
    return list(merged.values())


def _read_analytics_daily_aggregates(day_keys: list[str]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    pending = [
        key
        for day_key in day_keys
        for key in (day_key, *_analytics_aggregate_shard_keys(day_key))
    ]
    max_rounds = ceil(len(pending) / 100) + _ANALYTICS_AGGREGATE_BATCH_GET_RETRY_ROUNDS
    rounds = 0
    while pending and rounds < max_rounds:
        rounds += 1
        chunk, pending = pending[:100], pending[100:]
        response = dynamodb.batch_get_item(
            RequestItems={
                ANALYTICS_DAILY_AGGREGATES_TABLE: {"Keys": [{"dayKey": key} for key in chunk]},
            }
        )
        items.extend(response.get("Responses", {}).get(ANALYTICS_DAILY_AGGREGATES_TABLE, []))
        unprocessed = response.get("UnprocessedKeys", {}).get(ANALYTICS_DAILY_AGGREGATES_TABLE)
        if unprocessed and unprocessed.get("Keys"):
            pending = [key["dayKey"] for key in unprocessed["Keys"]] + pending
    return _merge_analytics_aggregate_shards(items)


def parse_scalar_aggregate_items(
    items: list[dict[str, Any]],
    platform_filter: str,
) -> dict[str, Any]:
    """Reconstruct the purely-additive ("category A") portion of
    build_analytics_overview's response shape from TASK-300.1/ADR-137's
    write-time daily aggregate items - no raw-event Scan needed for these
    fields. See _scalar_aggregate_increments for how attribute names are
    built (`namespace__platform__escaped-value-segment(s)`)."""
    platforms = ("web", "android", "ios", "unknown") if platform_filter == "all" else (platform_filter,)
    platform_set = set(platforms)

    event_counts: Counter = Counter()
    source_counts: Counter = Counter()
    platform_counts: Counter = Counter()
    language_counts: Counter = Counter()
    time_zone_counts: Counter = Counter()
    app_version_counts: Counter = Counter()
    platform_details = defaultdict(lambda: Counter({"total": 0, "exact": 0, "inferred": 0, "unknown": 0}))
    dilemma_counts: Counter = Counter()
    mode_selected_counts: Counter = Counter()
    share_clicked_counts: Counter = Counter()
    auth_prompt_shown_counts: Counter = Counter()
    auth_prompt_clicked_counts: Counter = Counter()
    challenge_share_ready_variant_counts: Counter = Counter()
    duel_guest_number_counts: Counter = Counter()
    has_anonymous_id_count = 0
    daily_additive: dict[str, dict[str, int]] = {}

    for item in items:
        day_key = str(item.get("dayKey", ""))
        day_bucket = daily_additive.setdefault(
            day_key, {"events": 0, "web": 0, "android": 0, "ios": 0, "unknown": 0}
        )
        for attribute_name, raw_value in item.items():
            if attribute_name in {"dayKey", "expirationTime"}:
                continue
            try:
                value = int(raw_value)
            except (TypeError, ValueError):
                continue
            parts = attribute_name.split("__")
            if len(parts) < 2:
                continue
            namespace, item_platform = parts[0], parts[1]
            if item_platform not in platform_set:
                continue
            value_parts = [_unescape_analytics_aggregate_segment(part) for part in parts[2:]]

            if namespace == "event" and len(value_parts) == 1:
                event_counts[value_parts[0]] += value
            elif namespace == "source" and len(value_parts) == 1:
                source_counts[value_parts[0]] += value
            elif namespace == "platform" and not value_parts:
                platform_counts[item_platform] += value
                day_bucket[item_platform] += value
                day_bucket["events"] += value
            elif namespace == "platformDetail" and len(value_parts) == 1:
                platform_details[item_platform][value_parts[0]] += value
            elif namespace == "language" and len(value_parts) == 1:
                language_counts[value_parts[0]] += value
            elif namespace == "timeZone" and len(value_parts) == 1:
                time_zone_counts[value_parts[0]] += value
            elif namespace == "appVersion" and len(value_parts) == 1:
                app_version_counts[value_parts[0]] += value
            elif namespace == "dilemma" and len(value_parts) == 1:
                dilemma_counts[value_parts[0]] += value
            elif namespace == "modeSelected" and len(value_parts) == 1:
                mode_selected_counts[value_parts[0]] += value
            elif namespace == "shareClicked" and len(value_parts) == 2:
                share_clicked_counts[(value_parts[0], value_parts[1])] += value
            elif namespace == "authPromptShown" and len(value_parts) == 1:
                auth_prompt_shown_counts[value_parts[0]] += value
            elif namespace == "authPromptClicked" and len(value_parts) == 1:
                auth_prompt_clicked_counts[value_parts[0]] += value
            elif namespace == "challengeShareReadyVariant" and len(value_parts) == 1:
                challenge_share_ready_variant_counts[value_parts[0]] += value
            elif namespace == "duelGuestNumber" and len(value_parts) == 1 and value_parts[0].isdigit():
                duel_guest_number_counts[int(value_parts[0])] += value
            elif namespace == "hasAnonymousId" and not value_parts:
                has_anonymous_id_count += value

    auth_prompt_ctr = []
    for surface in sorted(set(auth_prompt_shown_counts) | set(auth_prompt_clicked_counts)):
        shown = auth_prompt_shown_counts[surface]
        clicked = auth_prompt_clicked_counts[surface]
        auth_prompt_ctr.append({
            "surface": surface,
            "shown": shown,
            "clicked": clicked,
            "clickThroughPct": round((clicked / shown) * 100, 1) if shown else None,
        })

    return {
        "eventCounts": [
            {"eventName": name, "count": count} for name, count in event_counts.most_common()
        ],
        "sourceCounts": dict(source_counts),
        "platformCounts": dict(platform_counts),
        "platformBreakdown": [
            {"platform": platform_name, **dict(platform_details[platform_name])}
            for platform_name in ("web", "android", "ios", "unknown")
        ],
        "languageCounts": dict(language_counts),
        "timeZoneCounts": dict(time_zone_counts),
        "appVersionCounts": dict(app_version_counts),
        "topDilemmas": [
            {"dilemmaId": dilemma_id, "events": count}
            for dilemma_id, count in dilemma_counts.most_common(12)
        ],
        "interactionBreakdowns": {
            "modeSelected": [
                {"mode": mode, "count": count} for mode, count in mode_selected_counts.most_common()
            ],
            "shareClicked": [
                {"channel": channel, "objectType": object_type, "count": count}
                for (channel, object_type), count in share_clicked_counts.most_common()
            ],
            "authPromptCtr": auth_prompt_ctr,
            "duelGuestNumber": _duel_guest_number_rows(duel_guest_number_counts),
        },
        "dailyAdditive": daily_additive,
        # Not a dashboard field itself - build_analytics_overview's
        # aggregate-derived path feeds this into _creative_variant_rows
        # alongside TASK-300.2's completions Sets (parse_set_aggregate_items).
        "challengeShareReadyVariantCounts": challenge_share_ready_variant_counts,
        # Not a dashboard field itself - build_analytics_overview's
        # aggregate-derived path uses this for dataQuality.anonymousIdentityCoveragePct.
        "hasAnonymousIdCount": has_anonymous_id_count,
    }


# TASK-300.2/ADR-137 category B: reconstructs every identity-Set-based
# dashboard field (funnels, retention, viral/variant/experiment conversion)
# from the same write-time daily aggregate items parse_scalar_aggregate_items
# already reads - no second table, no second fetch. Boto3's DynamoDB
# resource deserializes a String Set attribute into a Python `set`, which is
# how this distinguishes a category-B attribute from a category-A Decimal
# one on the same item.
def parse_set_aggregate_items(
    items: list[dict[str, Any]],
    platform_filter: str,
) -> dict[str, Any]:
    platforms = ("web", "android", "ios", "unknown") if platform_filter == "all" else (platform_filter,)
    platform_set = set(platforms)

    funnel_stage_identities: dict[str, set[str]] = defaultdict(set)
    daily_stage_identities: dict[str, set[str]] = defaultdict(set)
    party_stage_identities: dict[str, set[str]] = defaultdict(set)
    party_host_action_identities: dict[str, set[str]] = defaultdict(set)
    duel_stage_identities: dict[str, set[str]] = defaultdict(set)
    push_stage_identities: dict[str, set[str]] = defaultdict(set)
    push_action_identities: dict[str, set[str]] = defaultdict(set)
    push_trigger_identities: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    active_identities_by_day: dict[str, set[str]] = defaultdict(set)
    active_sessions_by_day: dict[str, set[str]] = defaultdict(set)
    viral_completions_by_channel: dict[str, set[str]] = defaultdict(set)
    variant_completions_by_variant: dict[str, set[str]] = defaultdict(set)
    experiment_exposed: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    experiment_converted: dict[str, set[str]] = defaultdict(set)

    for item in items:
        day_key = str(item.get("dayKey", ""))
        for attribute_name, raw_value in item.items():
            if attribute_name in {"dayKey", "expirationTime"} or not isinstance(raw_value, set):
                continue
            parts = attribute_name.split("__")
            if len(parts) < 2:
                continue
            namespace, item_platform = parts[0], parts[1]
            if item_platform not in platform_set:
                continue
            value_parts = [_unescape_analytics_aggregate_segment(part) for part in parts[2:]]
            identities = {str(identity) for identity in raw_value}
            if not identities:
                continue

            if namespace == "activeIdentity" and not value_parts:
                active_identities_by_day[day_key] |= identities
            elif namespace == "activeSession" and not value_parts:
                active_sessions_by_day[day_key] |= identities
            elif namespace == "funnelStage" and len(value_parts) == 1:
                funnel_stage_identities[value_parts[0]] |= identities
            elif namespace == "dailyStage" and len(value_parts) == 1:
                daily_stage_identities[value_parts[0]] |= identities
            elif namespace == "partyStage" and len(value_parts) == 1:
                party_stage_identities[value_parts[0]] |= identities
            elif namespace == "partyHostAction" and len(value_parts) == 1:
                party_host_action_identities[value_parts[0]] |= identities
            elif namespace == "duelStage" and len(value_parts) == 1:
                duel_stage_identities[value_parts[0]] |= identities
            elif namespace == "pushStage" and len(value_parts) == 1:
                push_stage_identities[value_parts[0]] |= identities
            elif namespace == "pushAction" and len(value_parts) == 1:
                push_action_identities[value_parts[0]] |= identities
            elif namespace == "pushTrigger" and len(value_parts) == 2:
                push_trigger_identities[value_parts[0]][value_parts[1]] |= identities
            elif namespace == "viralCompletion" and len(value_parts) == 1:
                viral_completions_by_channel[value_parts[0]] |= identities
            elif namespace == "variantCompletion" and len(value_parts) == 1:
                variant_completions_by_variant[value_parts[0]] |= identities
            elif namespace == "experimentExposure" and len(value_parts) == 2:
                experiment_exposed[value_parts[0]][value_parts[1]] |= identities
            elif namespace == "experimentConversion" and len(value_parts) == 1:
                experiment_converted[value_parts[0]] |= identities

    return {
        "funnelStageIdentities": dict(funnel_stage_identities),
        "dailyStageIdentities": dict(daily_stage_identities),
        "partyStageIdentities": dict(party_stage_identities),
        "partyHostActionIdentities": dict(party_host_action_identities),
        "duelStageIdentities": dict(duel_stage_identities),
        "pushStageIdentities": dict(push_stage_identities),
        "pushActionIdentities": dict(push_action_identities),
        "pushTriggerIdentities": {
            trigger: dict(stages) for trigger, stages in push_trigger_identities.items()
        },
        "activeIdentitiesByDay": dict(active_identities_by_day),
        "activeSessionsByDay": dict(active_sessions_by_day),
        "viralCompletionsByChannel": dict(viral_completions_by_channel),
        "variantCompletionsByVariant": dict(variant_completions_by_variant),
        "experimentExposedByName": {
            name: dict(variants) for name, variants in experiment_exposed.items()
        },
        "experimentConvertedByName": dict(experiment_converted),
    }


def _identity_active_days_from_daily_sets(
    active_identities_by_day: dict[str, set[str]],
) -> dict[str, set]:
    """Inverts parse_set_aggregate_items' per-day active-identity Sets into
    the dict[identity, set[date]] shape _retention_rates_from_identity_active_days
    expects - the same structure build_retention_cohorts builds from raw
    events, just assembled from unioned per-day Sets instead."""
    identity_active_days: dict[str, set] = defaultdict(set)
    for day_key, identities in active_identities_by_day.items():
        try:
            day = date.fromisoformat(day_key)
        except ValueError:
            continue
        for identity in identities:
            identity_active_days[identity].add(day)
    return dict(identity_active_days)


def _get_daily_moral_crime_current_aggregate() -> list[dict[str, Any]]:
    """Read only today's non-linkable aggregate row for the admin dashboard.

    The primary key is known from the server-owned global Daily window, so a
    single projected `GetItem` avoids scanning any participant rows and keeps
    the extra admin read negligible within the existing 60-second cache.
    """
    day_key = _daily_moral_crime_window()["dayKey"]
    item = daily_moral_crime_votes_table.get_item(
        Key={"dayKey": day_key, "entryKey": DAILY_MORAL_CRIME_AGGREGATE_KEY},
        ProjectionExpression="dayKey, entryKey, firstVotes, secondVotes",
    ).get("Item")
    return [item] if item else []

def _masked_identity(identity: str) -> str:
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:10]

def _count_registered_users() -> int:
    """Full-table Scan count of real user records, excluding anon# claim-lock
    rows. TASK-300.5/ADR-137: no longer called by the live request path -
    /admin/analytics/overview reads _read_registered_user_count() instead.
    Kept only as the one-off seed this repo's history used once to
    initialize REGISTERED_USER_COUNT_SENTINEL_SUB's counter to the accurate
    pre-existing total before the write-time counter took over; safe to
    call again by hand if that counter is ever suspected to have drifted,
    but never on any request path."""
    total = 0
    scan_kwargs = {
        "Select": "COUNT",
        "FilterExpression": "attribute_exists(createdAt) AND attribute_not_exists(claimedAt)",
    }
    while True:
        response = users_table.scan(**scan_kwargs)
        total += response.get("Count", 0)
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        scan_kwargs["ExclusiveStartKey"] = last_key
    return total


# TASK-300.5/ADR-137: sentinel key for the write-time registered-user
# counter, stored in users_table itself (same "sentinel row alongside real
# rows" pattern daily_moral_crime_votes already uses for its own aggregate).
# Cognito subs are UUIDs and can never collide with this literal string.
# _sweep_expired_accounts already skips any row without `createdAt`
# (retention_sweep never touches this row), and every other users_table
# access is a direct GetItem/UpdateItem keyed by the caller's own
# authenticated sub, never a broad Scan/Query, so nothing else can collide
# with or be confused by it either.
REGISTERED_USER_COUNT_SENTINEL_SUB = "__registered_user_count__"


def _increment_registered_user_count() -> None:
    """Best-effort: a failure here must never break account creation/login,
    mirroring the same posture _apply_daily_aggregate_increments uses for
    its own write-time counters."""
    try:
        users_table.update_item(
            Key={"sub": REGISTERED_USER_COUNT_SENTINEL_SUB},
            UpdateExpression="ADD registeredUserCount :one",
            ExpressionAttributeValues={":one": 1},
        )
    except Exception as error:
        logger.error(f"Failed to increment registered user count: {error!s}")


def _read_registered_user_count() -> int:
    item = users_table.get_item(Key={"sub": REGISTERED_USER_COUNT_SENTINEL_SUB}).get("Item")
    return int(item["registeredUserCount"]) if item else 0


ABUSE_MONITORING_THRESHOLDS = {
    "watchPeakEventsPerMinute": 15,
    "suspiciousPeakEventsPerMinute": 30,
    "watchEventsPerPeriod": 100,
    "watchEventsPerDay": 250,
    "suspiciousEventsPerDay": 500,
    "rapidReplayDilemmas": 50,
    "rapidReplayMaxResults": 1,
    "rapidReplayMaxMinutes": 30,
}


def build_abuse_monitoring(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Flag anomalous patterns without returning IPs, user agents, or stable IDs."""
    grouped = defaultdict(list)
    for event in events:
        grouped[event["riskIdentity"]].append(event)

    rows = []
    for risk_identity, identity_events in grouped.items():
        event_counts = Counter(event["eventName"] for event in identity_events)
        minute_counts = Counter(event["occurredAt"] // 60000 for event in identity_events)
        day_counts = Counter(
            datetime.fromtimestamp(event["occurredAt"] / 1000, tz=timezone.utc).date().isoformat()
            for event in identity_events
        )
        timestamps = [event["occurredAt"] for event in identity_events]
        peak_per_minute = max(minute_counts.values(), default=0)
        peak_per_day = max(day_counts.values(), default=0)
        span_minutes = round((max(timestamps) - min(timestamps)) / 60000, 1) if timestamps else 0
        total_events = len(identity_events)
        reasons = []

        if any(event["knownAutomationSignature"] for event in identity_events):
            reasons.append("known_automation_signature")
        if peak_per_minute >= ABUSE_MONITORING_THRESHOLDS["suspiciousPeakEventsPerMinute"]:
            reasons.append("high_burst")
        elif peak_per_minute >= ABUSE_MONITORING_THRESHOLDS["watchPeakEventsPerMinute"]:
            reasons.append("elevated_burst")
        if peak_per_day >= ABUSE_MONITORING_THRESHOLDS["suspiciousEventsPerDay"]:
            reasons.append("high_daily_volume")
        elif peak_per_day >= ABUSE_MONITORING_THRESHOLDS["watchEventsPerDay"]:
            reasons.append("elevated_daily_volume")
        if (
            event_counts["dilemma_fetched"] >= ABUSE_MONITORING_THRESHOLDS["rapidReplayDilemmas"]
            and event_counts["results_analyzed"] <= ABUSE_MONITORING_THRESHOLDS["rapidReplayMaxResults"]
            and span_minutes <= ABUSE_MONITORING_THRESHOLDS["rapidReplayMaxMinutes"]
        ):
            reasons.append("rapid_replay_without_results")
        if total_events >= ABUSE_MONITORING_THRESHOLDS["watchEventsPerPeriod"]:
            reasons.append("high_period_volume")

        suspicious_reasons = {
            "known_automation_signature",
            "high_burst",
            "high_daily_volume",
            "rapid_replay_without_results",
        }
        if suspicious_reasons.intersection(reasons):
            risk = "suspicious"
        elif reasons:
            risk = "watch"
        else:
            risk = "normal"

        rows.append({
            "identity": _masked_identity(risk_identity),
            "identitySource": identity_events[0]["riskIdentitySource"],
            "risk": risk,
            "reasons": reasons,
            "events": total_events,
            "peakEventsPerMinute": peak_per_minute,
            "peakEventsPerDay": peak_per_day,
            "activeMinutes": span_minutes,
            "sessions": len({event["sessionId"] for event in identity_events}),
            "platform": Counter(event["platform"] for event in identity_events).most_common(1)[0][0],
            "dilemmasFetched": event_counts["dilemma_fetched"],
            "votesCast": event_counts["vote_cast"],
            "resultsAnalyzed": event_counts["results_analyzed"],
            "lastSeen": max(timestamps, default=0),
        })

    anomalies = [row for row in rows if row["risk"] != "normal"]
    risk_order = {"suspicious": 2, "watch": 1, "normal": 0}
    anomalies.sort(
        key=lambda row: (risk_order[row["risk"]], row["peakEventsPerMinute"], row["events"]),
        reverse=True,
    )
    return {
        "summary": {
            "observedIdentities": len(rows),
            "watch": sum(row["risk"] == "watch" for row in rows),
            "suspicious": sum(row["risk"] == "suspicious" for row in rows),
            "maxPeakEventsPerMinute": max(
                (row["peakEventsPerMinute"] for row in rows),
                default=0,
            ),
        },
        "thresholds": ABUSE_MONITORING_THRESHOLDS,
        "anomalies": anomalies[:25],
        "assessment": "Signals require human review and are not proof of automation.",
    }


def build_daily_moral_crime_analytics(
    events: list[dict[str, Any]],
    aggregate_rows: list[dict[str, Any]] | None,
    now_ms: int,
) -> dict[str, Any]:
    """Build the Daily panel from generic events plus one public aggregate.

    Event metrics can respect the selected platform filter. Vote distribution
    cannot be split by platform because the participation table intentionally
    stores no platform on its anonymous aggregate; explicitly label it global
    rather than implying a precision the data does not have.
    """
    stage_identities: dict[str, set[str]] = {stage: set() for stage, _ in DAILY_MORAL_CRIME_ANALYTICS_STAGES}
    for event in events:
        for stage, event_name in DAILY_MORAL_CRIME_ANALYTICS_STAGES:
            if event["eventName"] == event_name:
                stage_identities[stage].add(event["identity"])
    funnel = _identity_funnel_from_stage_identities(stage_identities, DAILY_MORAL_CRIME_ANALYTICS_STAGES)

    return {
        "eventFunnel": funnel,
        "currentAggregate": _daily_moral_crime_current_aggregate_section(aggregate_rows, now_ms),
    }


def _daily_moral_crime_current_aggregate_section(
    aggregate_rows: list[dict[str, Any]] | None,
    now_ms: int,
) -> dict[str, Any]:
    """TASK-300.2/ADR-137: factored out of build_daily_moral_crime_analytics
    so the write-time-aggregate path (which supplies its own `eventFunnel`
    from parsed Sets) can reuse this vote-tally section unchanged - it never
    depended on raw events in the first place, only on the separate
    `aggregate_rows` GetItem result."""
    current_day_key = _daily_moral_crime_window(
        datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc)
    )["dayKey"]
    current_aggregate = next(
        (
            row for row in (aggregate_rows or [])
            if row.get("dayKey") == current_day_key
            and row.get("entryKey") == DAILY_MORAL_CRIME_AGGREGATE_KEY
        ),
        {},
    )
    first_votes = int(current_aggregate.get("firstVotes", 0))
    second_votes = int(current_aggregate.get("secondVotes", 0))
    total_votes = first_votes + second_votes

    return {
        "available": aggregate_rows is not None,
        "dayKey": current_day_key,
        "scope": "all_platforms",
        "firstVotes": first_votes,
        "secondVotes": second_votes,
        "totalVotes": total_votes,
        "firstPct": round((first_votes / total_votes) * 100) if total_votes else 0,
        "secondPct": round((second_votes / total_votes) * 100) if total_votes else 0,
    }


def _identity_funnel_from_stage_identities(
    stage_identities: dict[str, set[str]],
    stages: tuple[tuple[str, str], ...],
    count_key: str = "identities",
) -> list[dict[str, Any]]:
    """TASK-300.2/ADR-137: the pure stage-count/percentage computation shared
    by every identity funnel (generic, Daily, Party Room, Moral Duel),
    factored out from the identity-set assembly so both the Scan-derived
    path (which builds `stage_identities` from raw events) and the
    write-time-aggregate path (TASK-300.2, which builds it from unioned
    per-day Sets) compute the final funnel the exact same way and can never
    disagree on the arithmetic."""
    funnel = []
    previous_count = None
    for stage, _ in stages:
        count = len(stage_identities.get(stage, set()))
        funnel.append({
            "stage": stage,
            count_key: count,
            "fromPreviousPct": (
                round((count / previous_count) * 100, 1) if previous_count else None
            ),
        })
        previous_count = count
    return funnel


def _without_answers_from_other_modes(stage_identities: dict[str, set[str]]) -> dict[str, set[str]]:
    """TASK-406: POST /vote writes vote_cast for Duel guests and readers of a
    book chapter too. They never complete the solo test, so they must not sit
    in its "answered" stage: an answer counts only for an identity that also
    started the test in the same window. Works on the stored daily Sets as
    well, so past days are corrected without a backfill."""
    return {
        **stage_identities,
        "answered": stage_identities.get("answered", set()) & stage_identities.get("test_started", set()),
    }


def _stage_identities_from_events(
    events: list[dict[str, Any]],
    stages: tuple[tuple[str, str], ...],
) -> dict[str, set[str]]:
    """Per-stage identity Sets for a (stage_key, event_name) stage list, one
    pass over events. Factored out of _build_identity_funnel (TASK-303) so a
    caller that needs the raw Sets themselves - not just the funnel counts
    derived from them, e.g. to intersect two stages - doesn't have to
    re-scan events a second time."""
    stage_identities: dict[str, set[str]] = {stage: set() for stage, _ in stages}
    for event in events:
        for stage, event_name in stages:
            if event["eventName"] == event_name:
                stage_identities[stage].add(event["identity"])
    return stage_identities


def _build_identity_funnel(
    events: list[dict[str, Any]],
    stages: tuple[tuple[str, str], ...],
) -> list[dict[str, Any]]:
    """Shared per-identity funnel builder (TASK-215): same shape as Daily
    Moral Crime's own inline version above, factored out since Party Room
    and Moral Duel both need the identical stage-set/identity-count logic."""
    return _identity_funnel_from_stage_identities(
        _stage_identities_from_events(events, stages), stages
    )


def _party_room_host_action_counts_from_identities(
    host_action_identities: dict[str, set[str]],
) -> dict[str, int]:
    return {
        key: len(host_action_identities.get(key, set()))
        for key, _ in PARTY_ROOM_HOST_ACTION_EVENTS
    }


def build_party_room_analytics(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Party Room dashboard panel (TASK-215): a per-participant funnel
    (entered -> voted -> shared) plus separate counts for the host-only
    actions, which would otherwise silently narrow a per-participant funnel
    down to "how many hosts" instead of "how many participants"."""
    host_action_identities: dict[str, set[str]] = {key: set() for key, _ in PARTY_ROOM_HOST_ACTION_EVENTS}
    for event in events:
        for key, event_name in PARTY_ROOM_HOST_ACTION_EVENTS:
            if event["eventName"] == event_name:
                host_action_identities[key].add(event["identity"])

    return {
        "eventFunnel": _build_identity_funnel(events, PARTY_ROOM_ANALYTICS_STAGES),
        "hostActions": _party_room_host_action_counts_from_identities(host_action_identities),
    }


def _push_action_counts_from_identities(
    action_identities: dict[str, set[str]],
) -> dict[str, int]:
    return {key: len(action_identities.get(key, set())) for key, _ in PUSH_ACTION_EVENTS}


def _push_trigger_rows(
    trigger_identities: dict[str, dict[str, set[str]]],
) -> list[dict[str, Any]]:
    rows = []
    for trigger in sorted(trigger_identities):
        delivered = len(trigger_identities[trigger].get("delivered", set()))
        opened = len(trigger_identities[trigger].get("opened", set()))
        rows.append({
            "trigger": trigger,
            "delivered": delivered,
            "opened": opened,
            "openRatePct": round((opened / delivered) * 100, 1) if delivered else None,
        })
    return rows


def build_push_analytics(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Web Push dashboard panel (TASK-275): prompt shown -> subscribed ->
    delivered -> opened per identity, plus the opt-out/failure counts that
    would otherwise vanish into the flat eventCounts list."""
    action_identities: dict[str, set[str]] = {key: set() for key, _ in PUSH_ACTION_EVENTS}
    trigger_identities: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for event in events:
        for key, event_name in PUSH_ACTION_EVENTS:
            if event["eventName"] == event_name:
                action_identities[key].add(event["identity"])
        stage = {"push_delivery_succeeded": "delivered", "push_notification_opened": "opened"}.get(event["eventName"])
        if stage:
            trigger_identities[event["properties"].get("trigger") or "unknown"][stage].add(event["identity"])
    return {
        "eventFunnel": _build_identity_funnel(events, PUSH_ANALYTICS_STAGES),
        "actions": _push_action_counts_from_identities(action_identities),
        "byTrigger": _push_trigger_rows(trigger_identities),
    }


def build_moral_duel_analytics(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Moral Duel dashboard panel (TASK-215): challenge created -> invite
    landing viewed -> joined -> completed -> compared. Intentionally counts
    distinct identities across both the creator and the invitee side of the
    invite, since the loop is inherently two-sided."""
    stage_identities = _stage_identities_from_events(events, MORAL_DUEL_ANALYTICS_STAGES)
    return {
        "eventFunnel": _identity_funnel_from_stage_identities(stage_identities, MORAL_DUEL_ANALYTICS_STAGES),
        "inviteesCreatingAnotherChallenge": _invitee_creates_another_challenge_rate(stage_identities),
    }


# TASK-216: the dashboard's flat per-event-name eventCounts cannot answer
# "which value" for a click that matters precisely because of its own
# property - which mode people actually pick from the home screen, which
# channel they share through. Both properties already pass ingest validation
# (backend_fastapi.py's validate_properties) and are not on the
# forbidden/identifying list, unlike challenge_token (TASK-200, unrelated
# pre-existing gap: dropped by an overly broad "token" substring filter).
INTERACTION_BREAKDOWN_SINGLE_PROPERTY_EVENTS = (
    ("modeSelected", "mode_selected", "mode"),
)


def _duel_guest_number_rows(counts: Counter) -> list[dict[str, Any]]:
    """TASK-391: joins by position on the link. The count at position N is the
    number of links that reached at least N guests."""
    return [{"guestNumber": number, "count": count} for number, count in sorted(counts.items())]


def build_interaction_breakdowns(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Property-level breakdowns for clicks the flat eventCounts list can't
    answer (TASK-216): which mode gets picked, which share channel gets
    used, and the login-prompt click-through rate per surface."""
    single_property_counts: dict[str, Counter] = {
        key: Counter() for key, _, _ in INTERACTION_BREAKDOWN_SINGLE_PROPERTY_EVENTS
    }
    share_clicked_counts: Counter = Counter()
    auth_prompt_shown: Counter = Counter()
    auth_prompt_clicked: Counter = Counter()
    duel_guest_number_counts: Counter = Counter()

    for event in events:
        properties = event["properties"]
        for key, event_name, property_key in INTERACTION_BREAKDOWN_SINGLE_PROPERTY_EVENTS:
            if event["eventName"] == event_name:
                value = properties.get(property_key)
                single_property_counts[key][str(value) if value is not None else "unknown"] += 1

        if event["eventName"] == "share_clicked":
            channel = str(properties.get("channel") or "unknown")
            object_type = str(properties.get("object_type") or "unknown")
            share_clicked_counts[(channel, object_type)] += 1
        elif event["eventName"] == "auth_prompt_shown":
            auth_prompt_shown[str(properties.get("surface") or "unknown")] += 1
        elif event["eventName"] == "auth_prompt_clicked":
            auth_prompt_clicked[str(properties.get("surface") or "unknown")] += 1
        elif event["eventName"] == "challenge_joined_client" and _duel_guest_number(properties):
            duel_guest_number_counts[_duel_guest_number(properties)] += 1

    auth_prompt_ctr = []
    for surface in sorted(set(auth_prompt_shown) | set(auth_prompt_clicked)):
        shown = auth_prompt_shown[surface]
        clicked = auth_prompt_clicked[surface]
        auth_prompt_ctr.append({
            "surface": surface,
            "shown": shown,
            "clicked": clicked,
            "clickThroughPct": round((clicked / shown) * 100, 1) if shown else None,
        })

    return {
        "modeSelected": [
            {"mode": mode, "count": count}
            for mode, count in single_property_counts["modeSelected"].most_common()
        ],
        "shareClicked": [
            {"channel": channel, "objectType": object_type, "count": count}
            for (channel, object_type), count in share_clicked_counts.most_common()
        ],
        "authPromptCtr": auth_prompt_ctr,
        "duelGuestNumber": _duel_guest_number_rows(duel_guest_number_counts),
    }


# TASK-41 AC#4/growth-plan Phase 0-1: same skeptical-analyst threshold
# TASK-166 established for challenge volume - withhold a rate rather than
# report a noisy one below this sample size. Shared by every experiment/
# cohort breakdown below (retention, and TASK-219/220/221/222's copy tests),
# not just retention, despite the name predating those.
RETENTION_MIN_COHORT_SAMPLE = 30


def _retention_rates_from_identity_active_days(
    identity_active_days: dict[str, set],
    now_ms: int,
) -> dict[str, Any]:
    """TASK-300.2/ADR-137: the pure D1/D7 cohort computation, factored out of
    build_retention_cohorts so the write-time-aggregate path (which
    reconstructs `identity_active_days` from unioned per-day Sets instead of
    from raw events) computes the exact same rates the same way.

    Active-user definition (documented, per TASK-41 AC#1): an identity that
    fired at least one analytics event on a given UTC calendar day - the
    same definition the existing daily trend already uses for its per-day
    user counts. Cohort day = the identity's earliest active day within the
    caller's already period/platform-filtered window (AC#3: exact and
    inferred platform never mix here because this function never re-scans
    raw rows - it only ever sees what build_analytics_overview already
    filtered to the caller's selected platform). An identity active before
    the window start is left-censored into the first day it appears in this
    window, which understates true tenure for cohorts near the window's
    start - documented in the response (`windowLeftCensored`) rather than
    silently assumed away. D1/D7 are pooled across all eligible cohort days,
    not shown per day, because per-day cohorts at this traffic volume are
    single-digit samples; only cohorts old enough for the D1/D7 checkpoint
    to already have happened count, and the rate is withheld below
    RETENTION_MIN_COHORT_SAMPLE identities rather than reported noisy.
    """
    active_user_definition = (
        "An identity with at least one analytics event on a given UTC calendar day."
    )

    def _empty_rate() -> dict[str, Any]:
        return {"cohortSize": 0, "retainedCount": 0, "retentionPct": None, "insufficientSample": True}

    if not identity_active_days:
        return {
            "activeUserDefinition": active_user_definition,
            "windowLeftCensored": True,
            "d1": _empty_rate(),
            "d7": _empty_rate(),
        }

    last_available_day = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).date()
    cohort_day_of = {identity: min(active_days) for identity, active_days in identity_active_days.items()}

    d1_cohort = d1_retained = d7_cohort = d7_retained = 0
    for identity, cohort_day in cohort_day_of.items():
        d1_checkpoint = cohort_day + timedelta(days=1)
        if d1_checkpoint <= last_available_day:
            d1_cohort += 1
            if d1_checkpoint in identity_active_days[identity]:
                d1_retained += 1
        d7_checkpoint = cohort_day + timedelta(days=7)
        if d7_checkpoint <= last_available_day:
            d7_cohort += 1
            if d7_checkpoint in identity_active_days[identity]:
                d7_retained += 1

    def _rate(retained: int, cohort: int) -> dict[str, Any]:
        return {
            "cohortSize": cohort,
            "retainedCount": retained,
            "retentionPct": (
                round(retained / cohort * 100, 1) if cohort >= RETENTION_MIN_COHORT_SAMPLE else None
            ),
            "insufficientSample": cohort < RETENTION_MIN_COHORT_SAMPLE,
        }

    return {
        "activeUserDefinition": active_user_definition,
        "windowLeftCensored": True,
        "d1": _rate(d1_retained, d1_cohort),
        "d7": _rate(d7_retained, d7_cohort),
    }


def build_retention_cohorts(
    events: list[dict[str, Any]],
    now_ms: int,
) -> dict[str, Any]:
    """D1/D7 cohort retention (TASK-41 AC#1) - Scan-derived wrapper around
    _retention_rates_from_identity_active_days; see that function's
    docstring for the active-user definition and cohort-day rules."""
    identity_active_days: dict[str, set] = defaultdict(set)
    for event in events:
        day = datetime.fromtimestamp(event["occurredAt"] / 1000, tz=timezone.utc).date()
        identity_active_days[event["identity"]].add(day)
    return _retention_rates_from_identity_active_days(identity_active_days, now_ms)


def _viral_coefficient_rows(
    share_attempts_by_channel: Counter,
    completions_by_channel: dict[str, set[str]],
) -> list[dict[str, Any]]:
    """TASK-300.2/ADR-137: pure computation, shared by the Scan-derived and
    write-time-aggregate paths - see build_viral_coefficient for the join
    semantics this implements."""
    channels = sorted(set(share_attempts_by_channel) | set(completions_by_channel))
    rows = []
    for channel in channels:
        attempts = share_attempts_by_channel.get(channel, 0)
        completions = len(completions_by_channel.get(channel, set()))
        rows.append({
            "channel": channel,
            "shareAttempts": attempts,
            "completedReferrals": completions,
            "viralCoefficient": round(completions / attempts, 3) if attempts else None,
        })
    return rows


def build_viral_coefficient(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per-channel viral coefficient proxy (TASK-41 AC#2): completed Duel
    referrals per share attempt, by channel. Joined through the anonymous
    utm_source tag TASK-33 puts on every outbound Duel share link (read back
    via the recipient's own event once they land on the tagged URL), not
    challenge_token - TASK-200 documents that token as deliberately excluded
    from analytics, the same treatment as room_code/public_id, so this
    intentionally does not depend on it.
    """
    share_attempts_by_channel: Counter = Counter()
    completions_by_channel: dict[str, set[str]] = defaultdict(set)

    for event in events:
        if event["eventName"] == "share_clicked":
            channel = str(event["properties"].get("channel") or "unknown")
            share_attempts_by_channel[channel] += 1
        elif event["eventName"] == "challenge_completed_client":
            channel = event["utm"].get("utm_source") or "untagged"
            completions_by_channel[channel].add(event["identity"])

    return _viral_coefficient_rows(share_attempts_by_channel, completions_by_channel)


def _creative_variant_rows(
    attempts_by_variant: Counter,
    completions_by_variant: dict[str, set[str]],
) -> list[dict[str, Any]]:
    """TASK-300.2/ADR-137: pure computation, shared by the Scan-derived and
    write-time-aggregate paths - see build_creative_variant_breakdown."""
    variants = sorted(set(attempts_by_variant) | set(completions_by_variant))
    rows = []
    for variant in variants:
        attempts = attempts_by_variant.get(variant, 0)
        completions = len(completions_by_variant.get(variant, set()))
        rows.append({
            "variant": variant,
            "shareAttempts": attempts,
            "completedReferrals": completions,
            "conversionRatePct": round(completions / attempts * 100, 1) if attempts else None,
        })
    return rows


def build_creative_variant_breakdown(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Conversion by share-creative variant (TASK-33 AC#3: "la conversione
    downstream e' visibile in analytics"). Attempts come from
    challenge_share_ready's own `variant` property (set once, at creation,
    regardless of which channel the creator later shares through);
    completions are joined via the anonymous `utm_content` tag every variant
    of the invite link carries (TASK-33), the same no-identifying-token
    pattern build_viral_coefficient uses for channel.
    """
    attempts_by_variant: Counter = Counter()
    completions_by_variant: dict[str, set[str]] = defaultdict(set)

    for event in events:
        if event["eventName"] == "challenge_share_ready":
            variant = str(event["properties"].get("variant") or "unknown")
            attempts_by_variant[variant] += 1
        elif event["eventName"] == "challenge_completed_client":
            variant = event["utm"].get("utm_content") or "untagged"
            completions_by_variant[variant].add(event["identity"])

    return _creative_variant_rows(attempts_by_variant, completions_by_variant)


def _invitee_creates_another_challenge_rate(
    duel_stage_identities: dict[str, set[str]],
) -> dict[str, Any]:
    """doc-2 validation gate "Invitees creating another challenge" (TASK-303):
    of every identity that was ever a Duel invitee (MORAL_DUEL_ANALYTICS_STAGES
    stage 'joined'), what fraction also ever created their own challenge
    (stage 'challengeCreated') within the same period - identity-Set
    intersection, not event-order comparison. A per-day write-time Set
    aggregate (TASK-300.2) has no cheap way to preserve within-window event
    order across days, the same constraint every other TASK-300.x dimension
    already accepts, so like every sibling gate here this answers "did both
    roles happen in the period", not "was the invite strictly before the
    challenge they went on to create". Withholds the rate below
    RETENTION_MIN_COHORT_SAMPLE invitees, same threshold/reasoning as
    build_retention_cohorts/build_experiment_breakdown. No challenge_token is
    read or exposed - purely an identity-Set intersection, the same privacy
    pattern build_viral_coefficient/build_creative_variant_breakdown already
    established for joining Duel sides without a token.
    """
    invitees = duel_stage_identities.get("joined", set())
    became_creator = invitees & duel_stage_identities.get("challengeCreated", set())
    trusted = len(invitees) >= RETENTION_MIN_COHORT_SAMPLE
    return {
        "invitees": len(invitees),
        "becameCreator": len(became_creator),
        "conversionRatePct": (
            round(len(became_creator) / len(invitees) * 100, 1) if invitees and trusted else None
        ),
        "insufficientSample": not trusted,
    }


def _experiment_breakdown_rows(
    exposed_by_variant: dict[str, set[str]],
    converted_identities: set[str],
) -> list[dict[str, Any]]:
    """TASK-300.2/ADR-137: pure computation, shared by the Scan-derived and
    write-time-aggregate paths - see build_experiment_breakdown."""
    rows = []
    for variant in sorted(exposed_by_variant):
        exposed = exposed_by_variant[variant]
        converted = len(exposed & converted_identities)
        trusted = len(exposed) >= RETENTION_MIN_COHORT_SAMPLE
        rows.append({
            "variant": variant,
            "exposed": len(exposed),
            "converted": converted,
            "conversionRatePct": round(converted / len(exposed) * 100, 1) if exposed and trusted else None,
            "insufficientSample": not trusted,
        })
    return rows


def build_experiment_breakdown(
    events: list[dict[str, Any]],
    exposure_event: str,
    conversion_event: str,
) -> list[dict[str, Any]]:
    """Generic same-identity exposure->conversion breakdown by variant
    (TASK-219/220/221/222): what fraction of identities exposed to each
    variant (via the `variant` property on `exposure_event`) went on to fire
    `conversion_event` at all - regardless of what variant, if any, the
    conversion event itself carries, since the variant that determines the
    outcome is the one the person was actually shown, not necessarily
    re-stated later. Unlike build_viral_coefficient/build_creative_variant_
    breakdown (which join two different people through an anonymous UTM tag
    because a Duel invite is inherently two-sided), every caller of this
    function is a single person's own funnel (shown a prompt -> clicked it;
    viewed the home screen -> picked a mode), so a plain identity-set
    intersection is enough - no link/token attribution needed at all. Like
    build_retention_cohorts, withholds the rate (not just rounds it) below
    RETENTION_MIN_COHORT_SAMPLE identities exposed, rather than report a
    variant's conversion as a clean-looking number off a handful of people.
    """
    exposed_by_variant: dict[str, set[str]] = defaultdict(set)
    converted_identities: set[str] = set()

    for event in events:
        if event["eventName"] == exposure_event:
            variant = str(event["properties"].get("variant") or "unknown")
            exposed_by_variant[variant].add(event["identity"])
        elif event["eventName"] == conversion_event:
            converted_identities.add(event["identity"])

    return _experiment_breakdown_rows(exposed_by_variant, converted_identities)


# TASK-219/220/221/222: (experiment name -> exposure event, conversion event)
# for every same-identity copy experiment build_experiment_breakdown covers.
# A single registry instead of four near-identical call sites keeps adding a
# fifth experiment a one-line change.
COPY_EXPERIMENTS = {
    "authPromptCopy": ("auth_prompt_shown", "auth_prompt_clicked"),
    "homeModeCopy": ("landing_viewed", "mode_selected"),
    "challengeButtonCopy": ("result_viewed", "challenge_share_ready"),
    "partyCreateCopy": ("party_home_viewed", "party_room_create_clicked"),
    # TASK-378: the Daily notification prompt. Only that prompt sends a
    # `variant`, so a Duel prompt view lands in the "unknown" row; a Daily
    # viewer who later turns on Duel notifications would count as converted
    # too, which is accepted until the Duel prompt has any traffic.
    "pushDailyPromptCopy": ("push_prompt_shown", "push_subscribed"),
}


def build_analytics_overview(
    legacy_rows: list[dict[str, Any]],
    product_rows: list[dict[str, Any]],
    days: int,
    now_ms: int | None = None,
    platform: str = "all",
    registered_users: int | None = None,
    daily_moral_crime_aggregates: list[dict[str, Any]] | None = None,
    aggregate_items: list[dict[str, Any]] | None = None,
    recent_activity_rows: tuple[list[dict[str, Any]], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Build privacy-safe aggregates used by both the web and Android dashboard.

    `aggregate_items` (TASK-300.1/ADR-137) are this window's write-time daily
    aggregate rows, when the caller has them. When present, every purely
    additive ("category A") field below is computed from them instead of
    from `events` - the Scan-derived versions stay in place only as the
    fallback for callers that don't pass aggregates (existing unit tests,
    and any environment without the table configured). `events` remains the
    only source for every field TASK-300.1 does not cover (funnels, abuse
    monitoring, retention, viral/experiment breakdowns, recentEvents,
    dataQuality, summary) until later TASK-300.x steps migrate those too.
    """
    now_ms = now_ms or int(time.time() * 1000)
    end_date = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).date()
    start_date = end_date - timedelta(days=days - 1)
    cutoff_ms = int(datetime(
        start_date.year,
        start_date.month,
        start_date.day,
        tzinfo=timezone.utc,
    ).timestamp() * 1000)
    events = [
        normalize_analytics_event(row, source)
        for source, rows in (("legacy", legacy_rows), ("product", product_rows))
        for row in rows
    ]
    events = [event for event in events if cutoff_ms <= event["occurredAt"] <= now_ms]
    if platform != "all":
        events = [event for event in events if event["platform"] == platform]

    event_counts = Counter(event["eventName"] for event in events)
    source_counts = Counter(event["source"] for event in events)
    language_counts = Counter(event["language"] for event in events)
    time_zone_counts = Counter(event["timeZone"] for event in events)
    app_version_counts = Counter(event["appVersion"] for event in events)
    platform_counts = Counter(event["platform"] for event in events)
    platform_resolution_counts = Counter(event["platformResolution"] for event in events)
    # A push the server sent someone is not that person being active (see
    # PUSH_SERVER_EVENTS), so it stays out of every "who was here" measure.
    activity_events = [event for event in events if not event["serverInitiated"]]
    sessions = {event["sessionId"] for event in activity_events if event["sessionId"] != "unknown"}
    identities = {event["identity"] for event in activity_events}
    anonymous_users = {event["anonymousUserId"] for event in activity_events if event["anonymousUserId"]}

    daily = {}
    for offset in range(days):
        date_key = (start_date + timedelta(days=offset)).isoformat()
        daily[date_key] = {
            "date": date_key,
            "events": 0,
            "sessions": set(),
            "users": set(),
            "web": 0,
            "android": 0,
            "ios": 0,
            "unknown": 0,
        }

    platform_details = defaultdict(lambda: Counter({"total": 0, "exact": 0, "inferred": 0, "unknown": 0}))
    dilemma_counts = Counter()
    funnel_identities: dict[str, set[str]] = {key: set() for key, _ in GENERIC_FUNNEL_STAGES}

    for event in events:
        day_key = datetime.fromtimestamp(event["occurredAt"] / 1000, tz=timezone.utc).date().isoformat()
        if day_key in daily:
            daily[day_key]["events"] += 1
            # TASK-300.5: matches summary.uniqueSessions' own definition just
            # below (excludes the "unknown" sessionId fallback) - previously
            # inconsistent, counting "unknown" as if it were one real shared
            # session per day.
            if event["sessionId"] != "unknown" and not event["serverInitiated"]:
                daily[day_key]["sessions"].add(event["sessionId"])
            if not event["serverInitiated"]:
                daily[day_key]["users"].add(event["identity"])
            daily[day_key][event["platform"]] += 1

        details = platform_details[event["platform"]]
        details["total"] += 1
        details[event["platformResolution"]] += 1

        dilemma_id = event["properties"].get("dilemma_id")
        if dilemma_id:
            dilemma_counts[str(dilemma_id)] += 1

        for stage_key, event_names in GENERIC_FUNNEL_STAGES:
            if event["eventName"] in event_names:
                funnel_identities[stage_key].add(event["identity"])

    # TASK-300.1/ADR-137: purely additive fields switch to the write-time
    # aggregates when the caller has them - see build_analytics_overview's
    # own docstring for why the Scan-derived Counters above stay in place as
    # the fallback rather than being removed in this step.
    scalar_aggregates = (
        parse_scalar_aggregate_items(aggregate_items, platform)
        if aggregate_items is not None
        else None
    )
    # TASK-300.2/ADR-137: identity-Set-based ("category B") fields switch to
    # the same write-time aggregate items when available - parsed from the
    # exact items scalar_aggregates already reads, no second fetch. See this
    # function's own docstring; `funnel`/`dailyMoralCrime`/`partyRoom`/
    # `moralDuel`/`retentionCohorts`/`viralCoefficient`/`creativeVariants`/
    # `copyExperiments` below all prefer set_aggregates when present, falling
    # back to the Scan-derived computation otherwise.
    set_aggregates = (
        parse_set_aggregate_items(aggregate_items, platform)
        if aggregate_items is not None
        else None
    )

    daily_rows = []
    for date_key, value in daily.items():
        row = {
            **value,
            "sessions": len(value["sessions"]),
            "users": len(value["users"]),
        }
        if scalar_aggregates is not None:
            additive = scalar_aggregates["dailyAdditive"].get(
                date_key, {"events": 0, "web": 0, "android": 0, "ios": 0, "unknown": 0}
            )
            row.update({
                "events": additive["events"],
                "web": additive["web"],
                "android": additive["android"],
                "ios": additive["ios"],
                "unknown": additive["unknown"],
            })
        if set_aggregates is not None:
            row["users"] = len(set_aggregates["activeIdentitiesByDay"].get(date_key, set()))
            row["sessions"] = len(set_aggregates["activeSessionsByDay"].get(date_key, set()))
        daily_rows.append(row)

    funnel = _identity_funnel_from_stage_identities(
        _without_answers_from_other_modes(
            set_aggregates["funnelStageIdentities"] if set_aggregates is not None else funnel_identities
        ),
        GENERIC_FUNNEL_STAGES,
        count_key="users",
    )

    total_events = len(events)
    exact_events = platform_resolution_counts["exact"]
    anonymous_events = sum(1 for event in events if event["anonymousUserId"])
    time_zone_events = sum(1 for event in events if event["timeZone"] != "unknown")

    # TASK-300.3/ADR-137: abuseMonitoring/recentEvents intentionally ignore
    # the caller's `days` window - they always look at the last
    # RECENT_ACTIVITY_WINDOW_HOURS, via recent_activity_rows (a bounded
    # Query, never the full-history events list above), still respecting
    # the platform filter like every other panel. Falls back to `events`
    # only for callers that don't pass recent_activity_rows (existing unit
    # tests, or a days window already narrower than the recent one).
    if recent_activity_rows is not None:
        recent_legacy_rows, recent_product_rows = recent_activity_rows
        recent_activity_events = [
            normalize_analytics_event(row, source)
            for source, rows in (("legacy", recent_legacy_rows), ("product", recent_product_rows))
            for row in rows
        ]
        if platform != "all":
            recent_activity_events = [
                event for event in recent_activity_events if event["platform"] == platform
            ]
    else:
        recent_activity_events = events

    recent_events = []
    for event in sorted(recent_activity_events, key=lambda row: row["occurredAt"], reverse=True)[:60]:
        recent_events.append({
            "occurredAt": event["occurredAt"],
            "eventName": event["eventName"],
            "source": event["source"],
            "platform": event["platform"],
            "platformResolution": event["platformResolution"],
            "language": event["language"],
            "appVersion": event["appVersion"],
            "identity": _masked_identity(event["identity"]),
            "properties": event["properties"],
        })
    abuse_monitoring = build_abuse_monitoring(recent_activity_events)
    abuse_monitoring["windowHours"] = RECENT_ACTIVITY_WINDOW_HOURS
    interaction_breakdowns = build_interaction_breakdowns(events)

    if set_aggregates is not None:
        daily_moral_crime = {
            "eventFunnel": _identity_funnel_from_stage_identities(
                set_aggregates["dailyStageIdentities"], DAILY_MORAL_CRIME_ANALYTICS_STAGES
            ),
            "currentAggregate": _daily_moral_crime_current_aggregate_section(
                daily_moral_crime_aggregates, now_ms
            ),
        }
        party_room = {
            "eventFunnel": _identity_funnel_from_stage_identities(
                set_aggregates["partyStageIdentities"], PARTY_ROOM_ANALYTICS_STAGES
            ),
            "hostActions": _party_room_host_action_counts_from_identities(
                set_aggregates["partyHostActionIdentities"]
            ),
        }
        push_notifications = {
            "eventFunnel": _identity_funnel_from_stage_identities(
                set_aggregates["pushStageIdentities"], PUSH_ANALYTICS_STAGES
            ),
            "actions": _push_action_counts_from_identities(set_aggregates["pushActionIdentities"]),
            "byTrigger": _push_trigger_rows(set_aggregates["pushTriggerIdentities"]),
        }
        moral_duel = {
            "eventFunnel": _identity_funnel_from_stage_identities(
                set_aggregates["duelStageIdentities"], MORAL_DUEL_ANALYTICS_STAGES
            ),
            "inviteesCreatingAnotherChallenge": _invitee_creates_another_challenge_rate(
                set_aggregates["duelStageIdentities"]
            ),
        }
        retention_cohorts = _retention_rates_from_identity_active_days(
            _identity_active_days_from_daily_sets(set_aggregates["activeIdentitiesByDay"]),
            now_ms,
        )
        # build_viral_coefficient's "share attempts" are already TASK-300.1's
        # shareClicked breakdown summed across object types per channel - no
        # new dimension needed for that half, only for the completions Set.
        share_attempts_by_channel: Counter = Counter()
        for row in scalar_aggregates["interactionBreakdowns"]["shareClicked"]:
            share_attempts_by_channel[row["channel"]] += row["count"]
        viral_coefficient = _viral_coefficient_rows(
            share_attempts_by_channel, set_aggregates["viralCompletionsByChannel"]
        )
        creative_variants = _creative_variant_rows(
            scalar_aggregates["challengeShareReadyVariantCounts"],
            set_aggregates["variantCompletionsByVariant"],
        )
        copy_experiments = {
            name: _experiment_breakdown_rows(
                set_aggregates["experimentExposedByName"].get(name, {}),
                set_aggregates["experimentConvertedByName"].get(name, set()),
            )
            for name in COPY_EXPERIMENTS
        }
    else:
        daily_moral_crime = build_daily_moral_crime_analytics(
            events,
            daily_moral_crime_aggregates,
            now_ms,
        )
        party_room = build_party_room_analytics(events)
        moral_duel = build_moral_duel_analytics(events)
        push_notifications = build_push_analytics(events)
        retention_cohorts = build_retention_cohorts(activity_events, now_ms)
        viral_coefficient = build_viral_coefficient(events)
        creative_variants = build_creative_variant_breakdown(events)
        copy_experiments = {
            name: build_experiment_breakdown(events, exposure_event, conversion_event)
            for name, (exposure_event, conversion_event) in COPY_EXPERIMENTS.items()
        }

    overview = {
        "generatedAt": now_ms,
        "period": {"days": days, "from": cutoff_ms, "to": now_ms, "platform": platform},
        "summary": {
            "totalEvents": total_events,
            "activeIdentities": len(identities),
            "knownAnonymousUsers": len(anonymous_users),
            "uniqueSessions": len(sessions),
            "registeredUsers": registered_users,
        },
        "sourceCounts": dict(source_counts),
        "platformCounts": dict(platform_counts),
        "platformBreakdown": [
            {"platform": platform, **dict(platform_details[platform])}
            for platform in ("web", "android", "ios", "unknown")
        ],
        "languageCounts": dict(language_counts),
        "timeZoneCounts": dict(time_zone_counts),
        "appVersionCounts": dict(app_version_counts),
        "eventCounts": [
            {"eventName": name, "count": count}
            for name, count in event_counts.most_common()
        ],
        "daily": daily_rows,
        "funnel": funnel,
        "topDilemmas": [
            {"dilemmaId": dilemma_id, "events": count}
            for dilemma_id, count in dilemma_counts.most_common(12)
        ],
        "recentEvents": recent_events,
        "recentEventsWindowHours": RECENT_ACTIVITY_WINDOW_HOURS,
        "abuseMonitoring": abuse_monitoring,
        "dailyMoralCrime": daily_moral_crime,
        "partyRoom": party_room,
        "moralDuel": moral_duel,
        "pushNotifications": push_notifications,
        "interactionBreakdowns": interaction_breakdowns,
        "retentionCohorts": retention_cohorts,
        "viralCoefficient": viral_coefficient,
        "creativeVariants": creative_variants,
        "copyExperiments": copy_experiments,
        "dataQuality": {
            "exactPlatformCoveragePct": round((exact_events / total_events) * 100, 1) if total_events else 0,
            "anonymousIdentityCoveragePct": round((anonymous_events / total_events) * 100, 1) if total_events else 0,
            "timeZoneCoveragePct": round((time_zone_events / total_events) * 100, 1) if total_events else 0,
            "platformResolution": dict(platform_resolution_counts),
            "historicalPlatformIsEstimated": platform_resolution_counts["inferred"] > 0,
        },
    }

    if scalar_aggregates is not None:
        overview.update({
            "sourceCounts": scalar_aggregates["sourceCounts"],
            "platformCounts": scalar_aggregates["platformCounts"],
            "platformBreakdown": scalar_aggregates["platformBreakdown"],
            "languageCounts": scalar_aggregates["languageCounts"],
            "timeZoneCounts": scalar_aggregates["timeZoneCounts"],
            "appVersionCounts": scalar_aggregates["appVersionCounts"],
            "eventCounts": scalar_aggregates["eventCounts"],
            "topDilemmas": scalar_aggregates["topDilemmas"],
            "interactionBreakdowns": scalar_aggregates["interactionBreakdowns"],
        })

    # TASK-300.5/ADR-137: the last two Scan-dependent fields.
    # `summary`/`dataQuality` are derived entirely from data
    # scalar_aggregates/set_aggregates already computed above - no new
    # fetch, no new Scan.
    if scalar_aggregates is not None and set_aggregates is not None:
        aggregate_identities: set[str] = set()
        for day_identities in set_aggregates["activeIdentitiesByDay"].values():
            aggregate_identities |= day_identities
        aggregate_sessions: set[str] = set()
        for day_sessions in set_aggregates["activeSessionsByDay"].values():
            aggregate_sessions |= day_sessions
        # identity == anonymousUserId whenever one was present (normalize_
        # analytics_event); the "legacy-session:" prefix is the synthetic
        # fallback used only when it was not, so filtering it out here
        # reproduces the Scan-derived {anonymousUserId for ... if truthy}
        # set without a dedicated write-time dimension of its own.
        aggregate_anonymous_users = {
            identity for identity in aggregate_identities
            if not identity.startswith("legacy-session:")
        }
        aggregate_total_events = sum(entry["count"] for entry in scalar_aggregates["eventCounts"])
        aggregate_exact_events = sum(row["exact"] for row in scalar_aggregates["platformBreakdown"])
        aggregate_time_zone_events = sum(
            count for time_zone, count in scalar_aggregates["timeZoneCounts"].items()
            if time_zone != "unknown"
        )
        aggregate_platform_resolution_counts: Counter = Counter()
        for row in scalar_aggregates["platformBreakdown"]:
            for resolution in ("exact", "inferred", "unknown"):
                if row[resolution]:
                    aggregate_platform_resolution_counts[resolution] += row[resolution]

        overview["summary"] = {
            "totalEvents": aggregate_total_events,
            "activeIdentities": len(aggregate_identities),
            "knownAnonymousUsers": len(aggregate_anonymous_users),
            "uniqueSessions": len(aggregate_sessions),
            "registeredUsers": registered_users,
        }
        overview["dataQuality"] = {
            "exactPlatformCoveragePct": (
                round((aggregate_exact_events / aggregate_total_events) * 100, 1) if aggregate_total_events else 0
            ),
            "anonymousIdentityCoveragePct": (
                round((scalar_aggregates["hasAnonymousIdCount"] / aggregate_total_events) * 100, 1)
                if aggregate_total_events else 0
            ),
            "timeZoneCoveragePct": (
                round((aggregate_time_zone_events / aggregate_total_events) * 100, 1) if aggregate_total_events else 0
            ),
            "platformResolution": dict(aggregate_platform_resolution_counts),
            "historicalPlatformIsEstimated": aggregate_platform_resolution_counts["inferred"] > 0,
        }

    return overview

@app.get("/admin/analytics/overview")
async def analytics_overview(
    request: Request,
    days: int = Query(default=30, ge=1, le=90),
    platform: str = Query(default="all", pattern=r"^(all|web|android|ios|unknown)$"),
):
    """Aggregate legacy and product analytics without returning raw identifiers."""
    require_analytics_admin(request)

    cache_key = (days, platform)
    cached = _analytics_overview_cache.get(cache_key)
    if cached and (time.time() - cached["createdAt"]) < 60:
        return cached["value"]

    now_ms = int(time.time() * 1000)
    end_date = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).date()
    start_date = end_date - timedelta(days=days - 1)
    day_keys = [(start_date + timedelta(days=offset)).isoformat() for offset in range(days)]

    try:
        try:
            registered_users = _read_registered_user_count()
        except ClientError as error:
            logger.warning("Unable to read registered user count: %s", str(error))
            registered_users = None

        try:
            daily_moral_crime_aggregates = _get_daily_moral_crime_current_aggregate()
        except ClientError as error:
            # A transient Daily-table issue must not hide the entire admin
            # dashboard. The dedicated panel marks its aggregate unavailable
            # instead of substituting a misleading zero.
            logger.warning("Unable to read Daily Moral Crime aggregates: %s", str(error))
            daily_moral_crime_aggregates = None

        # TASK-300.5/ADR-137: this endpoint no longer Scans user_analytics/
        # product_events at all (TASK-300.1-.4 backfilled and now cover
        # every field that used to need the raw rows) - aggregate_items and
        # recent_activity_rows are the *only* source for the response
        # below, so a read failure here is no longer safe to silently
        # degrade from: it propagates to the outer except and returns 503,
        # rather than showing a misleadingly empty dashboard.
        aggregate_items = _read_analytics_daily_aggregates(day_keys)
        recent_activity_rows = _read_recent_activity_rows(now_ms)

        overview = build_analytics_overview(
            [],
            [],
            days,
            now_ms=now_ms,
            platform=platform,
            registered_users=registered_users,
            daily_moral_crime_aggregates=daily_moral_crime_aggregates,
            aggregate_items=aggregate_items,
            recent_activity_rows=recent_activity_rows,
        )
        _analytics_overview_cache[cache_key] = {"createdAt": time.time(), "value": overview}
        return overview
    except ClientError as error:
        logger.error("Unable to aggregate analytics: %s", str(error))
        raise HTTPException(status_code=503, detail="Analytics data is temporarily unavailable")

@app.post("/vote")
async def vote(vote_request: VoteRequest, request: Request):
    """
    Record a vote for a dilemma

    - **_id**: The dilemma ID
    - **vote**: Either 'yes' or 'no'
    """
    try:
        dilemma_id = vote_request.id
        vote_type = vote_request.vote.lower()

        # Validate vote type
        if vote_type not in ['yes', 'no']:
            raise HTTPException(
                status_code=400,
                detail="Invalid vote type. Must be 'yes' or 'no'."
            )

        # Determine which count to increment
        count_attribute = 'yesCount' if vote_type == 'yes' else 'noCount'

        # Update the vote count in DynamoDB
        response = table.update_item(
            Key={'_id': dilemma_id},
            UpdateExpression=f'SET {count_attribute} = if_not_exists({count_attribute}, :start) + :inc',
            ExpressionAttributeValues={
                ':inc': 1,
                ':start': 0
            },
            ReturnValues='UPDATED_NEW'
        )

        logger.info(f"Successfully incremented {count_attribute} for dilemma_id: {dilemma_id}")

        # Track analytics event
        session_id = extract_session_id(request)
        track_analytics_event(
            session_id=session_id,
            action_type="vote_cast",
            action_data={
                "dilemma_id": dilemma_id,
                "vote_type": vote_type
            },
            user_agent=request.headers.get("User-Agent"),
            ip_address=request.client.host if request.client else None,
            **extract_client_analytics_context(request),
        )

        return {
            "message": f"Successfully recorded your '{vote_type}' vote.",
            "updated": decimal_to_native(response.get('Attributes', {}))
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in /vote: {e!s}")
        raise HTTPException(status_code=500, detail="Vote recording is unavailable")

@app.get("/get-dilemma", response_model=DilemmaResponse, response_model_by_alias=True)
async def get_dilemma(request: Request, language: str = "en", exclude: str = ""):
    """
    Get a random dilemma from DynamoDB, excluding already seen dilemmas

    Returns a random dilemma with all its attributes in the specified language.

    - **language**: Language code (e.g., 'en', 'it')
    - **exclude**: Comma-separated list of dilemma IDs to exclude (e.g., 'id1,id2,id3')
    """
    try:
        # Validate language parameter
        if not language or len(language) > 10 or not language.isalpha():
            raise HTTPException(status_code=400, detail="Invalid language parameter")

        # Parse excluded IDs
        excluded_ids = set()
        if exclude:
            # Split by comma and clean up
            excluded_ids = set(id.strip() for id in exclude.split(',') if id.strip())
            # Limit to prevent abuse
            if len(excluded_ids) > 1000:
                raise HTTPException(status_code=400, detail="Too many excluded IDs")

        # TASK-302/ADR-137: a Query against LanguageIndex, fully paginated
        # (_query_all) - this used to be a single, unpaginated table.scan()
        # call on the app's most-called endpoint, which both cost more RCU
        # than necessary and silently capped at one ~1MB Scan page (no error
        # if the catalog ever grew past that, just a quietly shrunken pool).
        items = _query_all(
            table,
            IndexName="LanguageIndex",
            KeyConditionExpression="#lang = :language",
            ExpressionAttributeNames={"#lang": "language"},
            ExpressionAttributeValues={":language": language},
        )

        if not items:
            logger.warning(f"No dilemmas found for language: {language}")
            raise HTTPException(status_code=404, detail=f"No dilemmas found for language: {language}")

        # Filter out excluded dilemmas
        available_items = [item for item in items if item.get('_id') not in excluded_ids]

        # If all dilemmas have been seen, reset and use all dilemmas
        if not available_items:
            logger.info(f"All dilemmas seen for language {language}, resetting pool")
            available_items = items

        # Select a random dilemma
        import random
        dilemma = random.choice(available_items)

        # Convert Decimal types to native Python types
        dilemma = decimal_to_native(dilemma)

        # Ensure all required fields have default values
        dilemma.setdefault('yesCount', 0)
        dilemma.setdefault('noCount', 0)

        logger.info(f"Retrieved dilemma: {dilemma.get('_id')} in language: {language}")

        # Track analytics event
        session_id = extract_session_id(request)
        track_analytics_event(
            session_id=session_id,
            action_type="dilemma_fetched",
            action_data={
                "dilemma_id": dilemma.get('_id'),
                "source": "database"
            },
            language=language,
            user_agent=request.headers.get("User-Agent"),
            ip_address=request.client.host if request.client else None,
            **extract_client_analytics_context(request),
        )

        return dilemma

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in /get-dilemma: {e!s}")
        raise HTTPException(status_code=500, detail="Unable to fetch a dilemma")

@app.post("/generate-dilemma")
async def generate_dilemma(request: Request, language: str = "en"):
    """
    Generate a new dilemma using Groq AI API, inspired by existing dilemmas from DynamoDB

    Returns a newly generated ethical dilemma in the specified language
    """
    try:
        # Validate language parameter
        if not language or len(language) > 10 or not language.isalpha():
            raise HTTPException(status_code=400, detail="Invalid language parameter")

        api_key = get_groq_api_key()

        # Fetch sample dilemmas from DynamoDB to use as style/context examples
        sample_dilemmas = []
        try:
            response = table.scan(
                FilterExpression='attribute_exists(#lang) AND #lang = :language',
                ExpressionAttributeNames={
                    '#lang': 'language'
                },
                ExpressionAttributeValues={
                    ':language': language
                },
                Limit=5  # Get up to 5 sample dilemmas
            )
            
            sample_items = response.get('Items', [])
            sample_dilemmas = [decimal_to_native(item) for item in sample_items]
            logger.info(f"Retrieved {len(sample_dilemmas)} sample dilemmas for language: {language}")
        except Exception as e:
            logger.warning(f"Could not fetch sample dilemmas: {e!s}")
            sample_dilemmas = []

        # Build the examples string from database dilemmas
        examples_text = ""
        if sample_dilemmas:
            examples_text = "\n\nHere are some examples of the style and complexity I'm looking for:\n"
            for i, dilemma in enumerate(sample_dilemmas[:3], 1):
                examples_text += f"\nExample {i}:\n"
                examples_text += f'{{"dilemma": "{dilemma.get("dilemma", "")[:100]}...", '
                examples_text += f'"firstAnswer": "{dilemma.get("firstAnswer", "")}", '
                examples_text += f'"secondAnswer": "{dilemma.get("secondAnswer", "")}", '
                examples_text += f'"teaseOption1": "{dilemma.get("teaseOption1", "")}", '
                examples_text += f'"teaseOption2": "{dilemma.get("teaseOption2", "")}"}}\n'

        # Define prompts for different languages
        if language == "it":
            prompt_content = (
                'Genera un NUOVO e UNICO dilemma etico (40-80 parole) con due opzioni difficili. '
                'IMPORTANTE: Crea un dilemma completamente nuovo e diverso da quelli che hai visto. '
                'Non copiare o modificare gli esempi forniti - crea qualcosa di originale. '
                'Ogni opzione dovrebbe presentare un punto di vista valido ma contrastante, incoraggiando la riflessione. '
                'Aggiungi una leggera presa in giro per ogni opzione per rendere il dilemma più coinvolgente. '
                'Assicurati equilibrio e complessità, evitando scelte semplificate. '
                'Rispondi rigorosamente in formato JSON con la seguente struttura: '
                '{"dilemma": "...", "firstAnswer": "...", "secondAnswer": "...", '
                '"teaseOption1": "...", "teaseOption2": "..."} '
                f'{examples_text}'
                'FORMATTA LA RISPOSTA RIGOROSAMENTE NEL JSON CHE HO FORNITO! NIENT\'ALTRO CHE IL JSON DOVREBBE ESSERE NELLA TUA RISPOSTA. '
                'ASSICURATI CHE IL DILEMMA SIA COMPLETAMENTE NUOVO E NON UNA VARIAZIONE DEGLI ESEMPI!'
            )
        else:
            prompt_content = (
                'Generate a NEW and UNIQUE ethical dilemma (40-80 words) with two challenging options. '
                'IMPORTANT: Create a completely new and different dilemma from the ones you\'ve seen. '
                'Do not copy or modify the provided examples - create something original. '
                'Each option should present a valid but contrasting viewpoint, encouraging reflection. '
                'Add a light tease for each option to make the dilemma more engaging. '
                'Ensure balance and complexity, avoiding oversimplified choices. '
                'Respond strictly in JSON format with the following structure: '
                '{"dilemma": "...", "firstAnswer": "...", "secondAnswer": "...", '
                '"teaseOption1": "...", "teaseOption2": "..."} '
                f'{examples_text}'
                'FORMAT THE ANSWER STRICTLY IN THE JSON I PROVIDED! NOTHING BUT THE JSON SHOULD BE IN YOUR ANSWER. '
                'ENSURE THE DILEMMA IS COMPLETELY NEW AND NOT A VARIATION OF THE EXAMPLES!'
            )

        payload = {
            # "model" is set by call_groq_api_with_fallback from MODEL_FALLBACK_CHAIN.
            "messages": [
                {
                    "role": "user",
                    "content": prompt_content
                }
            ],
        }

        logger.info("Sending request to Groq API with fallback chain")
        api_response_json = call_groq_api_with_fallback(
            payload=payload,
            api_key=api_key,
            operation="Generate dilemma"
        )

        logger.info("Successfully generated dilemma from Groq API")

        # Track analytics event
        session_id = extract_session_id(request)
        track_analytics_event(
            session_id=session_id,
            action_type="dilemma_generated",
            action_data={
                "source": "ai_generated",
                "model": api_response_json.get("model", "unknown")
            },
            language=language,
            user_agent=request.headers.get("User-Agent"),
            ip_address=request.client.host if request.client else None,
            **extract_client_analytics_context(request),
        )

        return api_response_json

    except requests.exceptions.RequestException as e:
        logger.error(f"Request error in /generate-dilemma: {e!s}")
        raise HTTPException(status_code=502, detail="Failed to connect to external API")
    except json.JSONDecodeError as e:
        logger.error(f"JSON decode error in /generate-dilemma: {e!s}")
        raise HTTPException(status_code=500, detail="Invalid JSON response from external API")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in /generate-dilemma: {e!s}")
        raise HTTPException(status_code=500, detail="Unable to generate a dilemma")

@app.post("/analyze-results")
async def analyze_results(analyze_request: AnalyzeResultsRequest, request: Request, language: str = "en"):
    """
    Analyze user's moral profile and generate a summary using Groq AI API

    Returns an AI-generated analysis of the user's moral choices in the specified language
    """
    try:
        # Validate language parameter
        if not language or len(language) > 10 or not language.isalpha():
            raise HTTPException(status_code=400, detail="Invalid language parameter")

        # Validate request data
        if not analyze_request.answers or len(analyze_request.answers) == 0:
            raise HTTPException(status_code=400, detail="No answers provided")
        if len(analyze_request.answers) > 100:
            raise HTTPException(status_code=400, detail="Too many answers provided")

        api_key = get_groq_api_key()

        # Calculate averages and the deterministic archetype match. This never
        # depends on Groq: archetype assignment must hold even when the AI
        # analysis below fails or is unavailable.
        averages = compute_dimension_averages(analyze_request.answers)
        archetype = assign_archetype(averages, language=language)

        # Create a summary of the moral profile
        profile_summary = ", ".join([f"{key}: {value}" for key, value in averages.items()])

        # Create detailed summary of dilemmas and choices if available
        if language == "it":
            dilemmas_summary = ""
            if analyze_request.dilemmasWithChoices and len(analyze_request.dilemmasWithChoices) > 0:
                dilemmas_summary = "\n\nEcco i dilemmi specifici che hanno affrontato e le loro scelte:\n"
                for i, d in enumerate(analyze_request.dilemmasWithChoices, 1):
                    dilemmas_summary += f"\n{i}. Dilemma: {d.dilemma}\n"
                    dilemmas_summary += f"   Opzioni: '{d.firstAnswer}' oppure '{d.secondAnswer}'\n"
                    dilemmas_summary += f"   Hanno scelto: '{d.chosenAnswer}'\n"

            prompt_content = (
                f'Stai analizzando il profilo morale di una persona basandoti sulle sue risposte a dilemmi etici. '
                f'Ecco i loro punteggi medi attraverso diverse categorie morali: {profile_summary}.'
                f'{dilemmas_summary}'
                f'\nUn motore deterministico separato ha gia\' assegnato loro l\'archetipo morale '
                f'"{archetype["name"]}", descritto cosi\': {archetype["description"]}'
                f'\nGenera un\'analisi ponderata, leggermente oscura e inquietante che: '
                f'1) Fa riferimento alle loro scelte SPECIFICHE nei dilemmi che hanno affrontato '
                f'2) Identifica i loro tratti morali dominanti basandosi sulle loro decisioni effettive '
                f'3) Spiega cosa rivelano le loro scelte sul loro carattere e priorità '
                f'4) Fornisce intuizioni su potenziali punti ciechi morali o punti di forza '
                f'5) Usa un tono che si adatta al tema "Moral Torture Machine" - misterioso, leggermente inquietante, ma perspicace '
                f'6) Si legge come un\'elaborazione naturale dell\'archetipo "{archetype["name"]}" gia\' assegnato: '
                f'questo testo verra\' mostrato come descrizione direttamente sotto il nome dell\'archetipo, quindi deve essere coerente con esso, non contraddirlo ne\' ripeterne semplicemente la descrizione parola per parola '
                f'Scrivi in seconda persona (rivolgendoti a "tu") e mantieni un tono inquietante e filosofico. '
                f'IMPORTANTE: Basa la tua analisi sulle scelte EFFETTIVE che hanno fatto, non solo sui punteggi numerici. '
                f'VINCOLO CRUCIALE (TASK-239): L\'analisi deve essere di MASSIMO 90 parole, scritta come due paragrafi '
                f'brevi separati da una riga vuota (mai un unico blocco di testo denso). Sii conciso e incisivo - '
                f'poche frasi che colpiscono, non un elenco esaustivo. '
                f'Non usare il formato JSON, restituisci solo il testo dell\'analisi direttamente.'
            )
        else:
            dilemmas_summary = ""
            if analyze_request.dilemmasWithChoices and len(analyze_request.dilemmasWithChoices) > 0:
                dilemmas_summary = "\n\nHere are the specific dilemmas they faced and their choices:\n"
                for i, d in enumerate(analyze_request.dilemmasWithChoices, 1):
                    dilemmas_summary += f"\n{i}. Dilemma: {d.dilemma}\n"
                    dilemmas_summary += f"   Options: '{d.firstAnswer}' or '{d.secondAnswer}'\n"
                    dilemmas_summary += f"   They chose: '{d.chosenAnswer}'\n"

            prompt_content = (
                f'You are analyzing a person\'s moral profile based on their responses to ethical dilemmas. '
                f'Here are their average scores across different moral categories: {profile_summary}.'
                f'{dilemmas_summary}'
                f'\nA separate deterministic engine has already assigned them the moral archetype '
                f'"{archetype["name"]}", described like this: {archetype["description"]}'
                f'\nGenerate a thoughtful, slightly dark and creepy analysis that: '
                f'1) References their SPECIFIC choices in the dilemmas they faced '
                f'2) Identifies their dominant moral traits based on their actual decisions '
                f'3) Explains what their choices reveal about their character and priorities '
                f'4) Provides insight into potential moral blind spots or strengths '
                f'5) Uses a tone that fits the "Moral Torture Machine" theme - mysterious, slightly unsettling, but insightful '
                f'6) Reads as a natural elaboration of the already-assigned "{archetype["name"]}" archetype: '
                f'this text will be shown as the description directly under the archetype\'s name, so it must stay '
                f'consistent with it rather than contradicting it or simply repeating its description verbatim '
                f'Write in second person (addressing "you") and maintain a haunting, philosophical tone. '
                f'IMPORTANT: Base your analysis on the ACTUAL choices they made, not just the numerical scores. '
                f'CRITICAL CONSTRAINT (TASK-239): The analysis must be MAXIMUM 90 words, written as two short '
                f'paragraphs separated by a blank line (never one dense block of text). Be concise and impactful - '
                f'a few sentences that land, not an exhaustive checklist. '
                f'Do not use JSON format, just return the analysis text directly.'
            )

        payload = {
            # "model" is set by call_groq_api_with_fallback from MODEL_FALLBACK_CHAIN.
            "messages": [
                {
                    "role": "user",
                    "content": prompt_content
                }
            ],
        }

        # The AI text is an enrichment, never the source of the archetype
        # (ADR-003/ADR-025): any failure past this point must still return the
        # already-computed archetype/averages in the body, not just an empty
        # error, so the frontend's core growth loop (Challenge CTA, share
        # cards) never depends on Groq being reachable (TASK-143).
        try:
            logger.info("Sending request to Groq API for results analysis with fallback chain")
            result = call_groq_api_with_fallback(
                payload=payload,
                api_key=api_key,
                operation="Analyze results"
            )
            analysis_text = result['choices'][0]['message']['content']
            logger.info("Successfully generated analysis from Groq API")
        except requests.exceptions.RequestException as e:
            logger.error(f"Request error in /analyze-results: {e!s}")
            return JSONResponse(
                status_code=502,
                content={
                    "analysis": None,
                    "averages": averages,
                    "archetype": archetype,
                    "aiUnavailable": True,
                    "error": "Failed to connect to external API",
                },
            )
        except HTTPException as e:
            logger.error(f"AI analysis failed in /analyze-results: {e.detail}")
            return JSONResponse(
                status_code=e.status_code,
                content={
                    "analysis": None,
                    "averages": averages,
                    "archetype": archetype,
                    "aiUnavailable": True,
                    "error": str(e.detail),
                },
            )
        except (json.JSONDecodeError, KeyError, IndexError) as e:
            logger.error(f"Invalid AI response in /analyze-results: {e!s}")
            return JSONResponse(
                status_code=502,
                content={
                    "analysis": None,
                    "averages": averages,
                    "archetype": archetype,
                    "aiUnavailable": True,
                    "error": "Invalid response from external API",
                },
            )

        # Track analytics event
        session_id = extract_session_id(request)
        track_analytics_event(
            session_id=session_id,
            action_type="results_analyzed",
            action_data={
                "num_dilemmas": len(analyze_request.answers),
                "averages": averages,
                "archetype_id": archetype["archetypeId"],
                "archetypes_version": archetype["archetypesVersion"],
            },
            language=language,
            user_agent=request.headers.get("User-Agent"),
            ip_address=request.client.host if request.client else None,
            **extract_client_analytics_context(request),
        )

        return {
            "analysis": analysis_text,
            "averages": averages,
            "archetype": archetype,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in /analyze-results: {e!s}")
        raise HTTPException(status_code=500, detail="Unable to analyze your results")

# Lambda handler
handler = Mangum(app, lifespan="off")

# For local development
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
