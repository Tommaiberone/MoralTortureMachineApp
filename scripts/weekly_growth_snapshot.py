"""Growth numbers in one command (TASK-396).

Reads the two analytics tables and writes totals only:

    backend/.venv/Scripts/python.exe scripts/weekly_growth_snapshot.py \\
        --profile mtm-analytics-ro --output snapshot.json

The output must stay safe to share: never add identifiers, tokens, free text
or anything else that comes from one person. Every label that a browser can
set is checked against a fixed list or a strict pattern first.
"""
import argparse
import json
import math
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DAY = 86_400_000
TABLE_PREFIX = "prod-moral-torture-machine"
# The group Duel link went live (ADR-170): Duel numbers before and after this
# moment are not comparable.
GROUP_DUEL_LIVE = int(datetime(2026, 12, 18, 15, 58, tzinfo=timezone.utc).timestamp() * 1000)
MIN_SAMPLE = 30
# Concluded tests whose old exposures would still look like a fresh winner.
ENDED_EXPERIMENTS = {"challengeButtonCopy"}  # ADR-158, ADR-169

INVITE_CAMPAIGNS = (
    "result_share", "duel_challenge", "duel_rematch", "duel_compare",
    "ask_the_audience", "spread_the_guilt", "party_recap",
)
# Share event -> campaign its link carries. share_clicked depends on the object.
SHARE_CAMPAIGNS = {
    "daily_moral_crime_audience_shared": "ask_the_audience",
    "dilemma_audience_share_clicked": "spread_the_guilt",
    "party_room_recap_shared": "party_recap",
    "share_card_downloaded": "result_share",
}
SHARE_EVENTS = (*SHARE_CAMPAIGNS, "share_clicked", "daily_moral_crime_shared")
ANSWERED = {"answer_selected", "vote_cast"}
COMPLETED = {"test_completed", "results_analyzed"}
RESULT = {"result_viewed", "results_analyzed"}
INVITE_LANDINGS = {"challenge_landing_viewed", "challenge_opened"}


def label(value, pattern=r"[a-z0-9_]{1,40}"):
    """Keep a browser-supplied label only when it has the expected shape."""
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else "other"


def rate(part, whole):
    return {"count": part, "of": whole, "pct": round(100 * part / whole, 1) if whole else None,
            "smallSample": whole < MIN_SAMPLE}


def campaign_of(event):
    campaign = (event.get("utm") or {}).get("utm_campaign")
    return campaign if campaign in INVITE_CAMPAIGNS else None


def z_score(converted_a, exposed_a, converted_b, exposed_b):
    if not exposed_a or not exposed_b:
        return None
    pooled = (converted_a + converted_b) / (exposed_a + exposed_b)
    error = math.sqrt(pooled * (1 - pooled) * (1 / exposed_a + 1 / exposed_b))
    return round((converted_a / exposed_a - converted_b / exposed_b) / error, 2) if error else None


class History:
    """First visit, active days and invite origin of every identity."""

    def __init__(self, events):
        self.events = sorted((e for e in events if not e["serverInitiated"]), key=lambda e: e["occurredAt"])
        self.first = {}
        self.days = defaultdict(set)
        self.invited = set()
        for event in self.events:
            who = event["identity"]
            first = self.first.setdefault(who, event)
            self.days[who].add(event["occurredAt"] // DAY)
            if event is first and campaign_of(event):
                self.invited.add(who)
            if event["eventName"] in INVITE_LANDINGS and event["occurredAt"] - first["occurredAt"] < 600_000:
                self.invited.add(who)

    def retention(self, start, end, day):
        """Identities first seen in the window and active again exactly `day` days later."""
        last_day = end // DAY
        cohort = [who for who, event in self.first.items()
                  if start <= event["occurredAt"] < end and event["occurredAt"] // DAY + day < last_day]
        back = [who for who in cohort if self.first[who]["occurredAt"] // DAY + day in self.days[who]]
        return rate(len(back), len(cohort))

    def window(self, start, end, platform=None):
        events = [e for e in self.events
                  if start <= e["occurredAt"] < end and (platform is None or e["platform"] == platform)]
        seen = defaultdict(set)
        for event in events:
            seen[event["eventName"]].add(event["identity"])
        who = lambda names: set().union(*(seen[n] for n in names))
        new = {i for i, e in self.first.items()
               if start <= e["occurredAt"] < end and (platform is None or e["platform"] == platform)}
        answered, completed, result = who(ANSWERED), who(COMPLETED), who(RESULT)
        return {
            "days": round((end - start) / DAY, 1),
            "people": len({e["identity"] for e in events}),
            "newPeople": len(new),
            "broughtByAPlayer": rate(len(new & self.invited), len(new)),
            "testCompletion": rate(len(answered & completed), len(answered)),
            "resultToShare": rate(len(result & seen["share_clicked"]), len(result)),
            "resultToDuelLink": rate(len(result & seen["challenge_share_ready"]), len(result)),
            "retentionD1": self.retention(start, end, 1) if platform is None else None,
            "retentionD7": self.retention(start, end, 7) if platform is None else None,
        }

    def duel(self, start, end):
        events = [e for e in self.events if start <= e["occurredAt"] < end]
        made, guests = {}, {}
        for event in self.events:
            if event["eventName"] == "challenge_share_ready":
                made.setdefault(event["identity"], event["occurredAt"])
        for event in events:
            who = event["identity"]
            if event["eventName"] == "challenge_landing_viewed" and made.get(who, end) >= event["occurredAt"]:
                guests.setdefault(who, event)
        did = defaultdict(set)
        numbers = Counter()
        for event in events:
            did[event["eventName"]].add(event["identity"])
            number = event["properties"].get("guest_number")
            if event["eventName"] == "challenge_joined_client" and isinstance(number, int) and 1 <= number <= 50:
                numbers["first" if number == 1 else "later"] += 1
        by_status = {}
        for status in ("open", "joined", "completed"):
            group = {who for who, e in guests.items() if e["properties"].get("status") == status}
            by_status[status] = {"guests": len(group), "joined": len(group & did["challenge_joined_client"]),
                                 "finished": len(group & did["challenge_completed_client"])}
        finished = did["challenge_completed_client"]
        return {
            "peopleWhoMadeALink": len(did["challenge_share_ready"]),
            "guests": len(guests),
            "guestsByStateOfTheLink": by_status,
            "joinsAsFirstGuest": numbers["first"],
            "joinsAsLaterGuest": numbers["later"],
            "guestsWhoFinished": rate(len(set(guests) & finished), len(guests)),
            "finishedGuestsWhoMadeTheirOwnLink": rate(
                len({who for who in finished if who in made and who in guests
                     and made[who] > guests[who]["occurredAt"]}), len(finished)),
        }

    def shares(self, start, end):
        """Completed shares, abandoned ones and the arrivals each link brought."""
        rows = defaultdict(Counter)
        arrivals = defaultdict(set)
        completed = set()
        for event in self.events:
            if not start <= event["occurredAt"] < end:
                continue
            name, properties, platform = event["eventName"], event["properties"], event["platform"]
            if name in COMPLETED:
                completed.add(event["identity"])
            if campaign_of(event):
                arrivals[campaign_of(event)].add(event["identity"])
            if name in SHARE_EVENTS:
                rows[self._surface(name, properties)][f"completed_{label(platform)}"] += 1
            elif name in ("share_sheet_dismissed", "share_failed"):
                outcome = "dismissed" if name == "share_sheet_dismissed" else "failed"
                surface = self._surface(properties.get("surface"), properties)
                rows[surface][f"{outcome}_{label(platform)}"] += 1
        return {
            "bySurface": {surface: dict(sorted(counts.items())) for surface, counts in sorted(rows.items())},
            "arrivalsByCampaign": {
                campaign: {"people": len(arrivals[campaign]), "finishedATest": len(arrivals[campaign] & completed)}
                for campaign in INVITE_CAMPAIGNS
            },
        }

    @staticmethod
    def _surface(name, properties):
        if name not in SHARE_EVENTS:
            return "other"
        detail = properties.get("object_type") or properties.get("format")
        return f"{name}:{label(detail)}" if detail else name

    def entry_points(self, start, end):
        """Search landings against every other web entry."""
        finished = {e["identity"] for e in self.events if e["eventName"] in COMPLETED}
        started = {e["identity"] for e in self.events if e["eventName"] in ("dilemma_fetched", *ANSWERED)}
        result = {}
        for name in ("search_landing", "other_web"):
            group = {who for who, e in self.first.items()
                     if start <= e["occurredAt"] < end and e["platform"] == "web"
                     and (e["eventName"] == "seo_landing_viewed") == (name == "search_landing")}
            result[name] = {"newPeople": len(group), "startedPlaying": rate(len(group & started), len(group)),
                            "finishedATest": rate(len(group & finished), len(group))}
        return result

    def android_versions(self, start, end):
        versions = defaultdict(set)
        for event in self.events:
            if start <= event["occurredAt"] < end and event["platform"] == "android":
                versions[label(event["appVersion"], r"\d{1,3}\.\d{1,3}\.\d{1,3}")].add(event["identity"])
        return {version: len(people) for version, people in sorted(versions.items())}


def experiments(overview):
    """Every running copy test, with the z score of each variant against the most seen one."""
    result = {}
    for name, rows in overview["copyExperiments"].items():
        if name in ENDED_EXPERIMENTS:
            continue
        rows = [row for row in rows if label(row["variant"]) not in ("other", "unknown")]
        if not rows:
            continue
        base = max(rows, key=lambda row: row["exposed"])
        result[name] = [{
            "variant": row["variant"], "converted": int(row["converted"]), "exposed": int(row["exposed"]),
            "zAgainstMostSeen": None if row is base else z_score(
                row["converted"], row["exposed"], base["converted"], base["exposed"]),
            "enoughPeople": not row["insufficientSample"],
        } for row in rows]
    return result


def build_snapshot(legacy_rows, product_rows, now_ms):
    from backend.src.backend_fastapi import build_analytics_overview, normalize_analytics_event

    history = History(
        [normalize_analytics_event(row, "legacy") for row in legacy_rows]
        + [normalize_analytics_event(row, "product") for row in product_rows]
    )
    overview = build_analytics_overview(
        legacy_rows=legacy_rows, product_rows=product_rows, days=90, now_ms=now_ms, platform="all",
    )
    month, week = now_ms - 30 * DAY, now_ms - 7 * DAY
    return {
        "generatedAt": datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "lastEventAt": datetime.fromtimestamp(history.events[-1]["occurredAt"] / 1000, tz=timezone.utc)
        .strftime("%Y-%m-%dT%H:%MZ") if history.events else None,
        "funnel": {
            "last7Days": history.window(week, now_ms),
            "last30Days": history.window(month, now_ms),
            "previous30Days": history.window(month - 30 * DAY, month),
            "last30DaysWeb": history.window(month, now_ms, "web"),
            "last30DaysAndroid": history.window(month, now_ms, "android"),
        },
        "duel": {
            "last30Days": history.duel(month, now_ms),
            "sinceGroupLink": history.duel(GROUP_DUEL_LIVE, now_ms),
            "sameLengthBeforeGroupLink": history.duel(2 * GROUP_DUEL_LIVE - now_ms, GROUP_DUEL_LIVE),
        },
        "shares": {"last7Days": history.shares(week, now_ms), "last30Days": history.shares(month, now_ms)},
        "entryPoints": {"last30Days": history.entry_points(month, now_ms)},
        "androidVersionsLast7Days": history.android_versions(week, now_ms),
        "experimentsLast90Days": experiments(overview),
        "readingNotes": [
            "People are browsers or installations, not accounts.",
            "smallSample means fewer than 30 people: do not decide on it.",
            "A variant wins only with abs(z) >= 1.96 and enoughPeople on both sides.",
            "Until 2026-12-18 about 14 new web people a week were our own page speed report (ADR-169).",
            "Android reports a share as dismissed also when the target does not cover the app, e.g. Copy.",
            "Duel numbers before 2026-12-18 describe links that worked for one guest only (ADR-170).",
        ],
    }


def scan_all(table):
    items, key = [], None
    while True:
        page = table.scan(**({"ExclusiveStartKey": key} if key else {}))
        items.extend(page["Items"])
        key = page.get("LastEvaluatedKey")
        if not key:
            return items


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", required=True)
    parser.add_argument("--profile", help="local AWS profile, e.g. mtm-analytics-ro")
    args = parser.parse_args()

    import boto3

    session = boto3.Session(profile_name=args.profile, region_name="eu-west-1")
    if session.client("sts").get_caller_identity()["Arn"].endswith(":root"):
        sys.exit("Refusing to run with root credentials.")
    dynamodb = session.resource("dynamodb")
    snapshot = build_snapshot(
        scan_all(dynamodb.Table(f"{TABLE_PREFIX}-user-analytics")),
        scan_all(dynamodb.Table(f"{TABLE_PREFIX}-product-events")),
        int(time.time() * 1000),
    )
    Path(args.output).write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
