import asyncio
import json
import os
import time
import unittest
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError
from fastapi import HTTPException
from starlette.requests import Request

os.environ.setdefault("AWS_EC2_METADATA_DISABLED", "true")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
os.environ.setdefault("AWS_DEFAULT_REGION", "eu-west-1")

from backend.src.backend_fastapi import (  # noqa: E402
    CreateChallengeRequest,
    CreateProfileRequest,
    DilemmaAnswer,
    SubmitChallengeRequest,
    compare_challenge,
    create_challenge,
    create_profile,
    get_dilemmas_by_ids,
    get_profile,
    join_challenge,
    open_challenge,
    rematch_challenge,
    revoke_challenge,
    submit_challenge,
)
from backend.src import backend_fastapi as backend_module  # noqa: E402


def request_with_headers(headers, path="/"):
    return Request({
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()],
    })


def conditional_check_failed():
    return ClientError(
        {"Error": {"Code": "ConditionalCheckFailedException", "Message": "The conditional request failed"}},
        "PutItem",
    )


SIX_DIMENSIONS = ["Empathy", "Integrity", "Responsibility", "Justice", "Altruism", "Honesty"]


def answers_payload(value):
    return [
        DilemmaAnswer(dilemmaBaseId=f"dilemma-{i}", chosenValues={d: value for d in SIX_DIMENSIONS})
        for i in range(3)
    ]


class CreateProfileTests(unittest.TestCase):
    def test_requires_anonymous_user_id_header(self):
        profiles_table = Mock()
        with patch.object(backend_module, "moral_profiles_table", profiles_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(create_profile(
                    CreateProfileRequest(answers=answers_payload(0.8), language="en"),
                    request_with_headers({}),
                ))
        self.assertEqual(raised.exception.status_code, 400)
        profiles_table.put_item.assert_not_called()

    def test_creates_a_profile_and_returns_its_archetype(self):
        profiles_table = Mock()
        with patch.object(backend_module, "moral_profiles_table", profiles_table):
            result = asyncio.run(create_profile(
                CreateProfileRequest(answers=answers_payload(0.85), language="en"),
                request_with_headers({"X-Anonymous-User-Id": "anon-1"}),
            ))

        self.assertIn("publicId", result)
        self.assertIn("archetypeId", result)
        stored_item = profiles_table.put_item.call_args.kwargs["Item"]
        self.assertEqual(stored_item["ownerAnonymousUserId"], "anon-1")
        self.assertEqual(stored_item["dilemmaBaseIds"], ["dilemma-0", "dilemma-1", "dilemma-2"])
        self.assertEqual(json.loads(stored_item["dimensionAverages"])["Empathy"], 0.85)
        self.assertIn("lastAccessedAt", stored_item)
        self.assertGreater(stored_item["expirationTime"], int(time.time()))


class GetProfileTests(unittest.TestCase):
    def test_404_when_profile_missing(self):
        profiles_table = Mock()
        profiles_table.get_item.return_value = {}
        with patch.object(backend_module, "moral_profiles_table", profiles_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(get_profile("missing", request_with_headers({})))
        self.assertEqual(raised.exception.status_code, 404)

    def test_excludes_owner_anonymous_user_id_from_the_public_response(self):
        profiles_table = Mock()
        profiles_table.get_item.return_value = {"Item": {
            "publicId": "pub-1",
            "ownerAnonymousUserId": "anon-secret",
            "dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS}),
            "createdAt": 1000,
        }}
        with patch.object(backend_module, "moral_profiles_table", profiles_table):
            result = asyncio.run(get_profile("pub-1", request_with_headers({}), language="en"))
        self.assertNotIn("ownerAnonymousUserId", result)
        self.assertNotIn("ownerAnonymousUserId", json.dumps(result))
        retention_call = profiles_table.update_item.call_args.kwargs
        self.assertIn("expirationTime", retention_call["UpdateExpression"])
        self.assertEqual(retention_call["ConditionExpression"], "attribute_exists(publicId)")

    def test_expired_profile_is_deleted_and_not_returned_while_ttl_is_pending(self):
        profiles_table = Mock()
        profiles_table.get_item.return_value = {"Item": {
            "publicId": "expired-profile",
            "dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS}),
            "createdAt": 1000,
            "expirationTime": 1,
        }}
        with patch.object(backend_module, "moral_profiles_table", profiles_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(get_profile("expired-profile", request_with_headers({}), language="en"))
        self.assertEqual(raised.exception.status_code, 404)
        profiles_table.delete_item.assert_called_once_with(Key={"publicId": "expired-profile"})

    def test_expired_profile_does_not_trigger_repeat_duel_login_gate(self):
        profiles_table = Mock()
        profiles_table.query.return_value = {"Items": [{
            "publicId": "expired-profile",
            "expirationTime": 1,
        }]}
        with patch.object(backend_module, "moral_profiles_table", profiles_table):
            has_prior_profile = backend_module._has_prior_profile("anon-1")

        self.assertFalse(has_prior_profile)
        profiles_table.delete_item.assert_called_once_with(Key={"publicId": "expired-profile"})

    def test_profile_touch_does_not_recreate_a_concurrently_deleted_profile(self):
        profiles_table = Mock()
        profiles_table.get_item.return_value = {"Item": {
            "publicId": "gone-profile",
            "dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS}),
            "createdAt": 1000,
        }}
        profiles_table.update_item.side_effect = conditional_check_failed()
        with patch.object(backend_module, "moral_profiles_table", profiles_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(get_profile("gone-profile", request_with_headers({}), language="en"))

        self.assertEqual(raised.exception.status_code, 404)

    def test_latest_profile_use_refreshes_its_retention(self):
        profiles_table = Mock()
        profiles_table.query.return_value = {"Items": [{
            "publicId": "active-profile",
            "ownerAnonymousUserId": "anon-1",
            "expirationTime": int(time.time()) + 1,
        }]}
        with patch.object(backend_module, "moral_profiles_table", profiles_table):
            profile = backend_module.get_latest_profile_for_anonymous_user("anon-1")

        self.assertEqual(profile["publicId"], "active-profile")
        update = profiles_table.update_item.call_args.kwargs
        self.assertEqual(update["Key"], {"publicId": "active-profile"})
        self.assertEqual(update["ConditionExpression"], "attribute_exists(publicId)")
        self.assertGreater(update["ExpressionAttributeValues"][":expiration_time"], int(time.time()))


class DilemmasByIdsTests(unittest.TestCase):
    def test_builds_language_specific_keys_and_preserves_order(self):
        response = {
            "Responses": {
                backend_module.DYNAMODB_TABLE: [
                    {"_id": "b-en", "dilemma": "B"},
                    {"_id": "a-en", "dilemma": "A"},
                ]
            }
        }
        dynamodb_mock = Mock()
        dynamodb_mock.batch_get_item.return_value = response
        with patch.object(backend_module, "dynamodb", dynamodb_mock):
            result = asyncio.run(get_dilemmas_by_ids("a,b", request_with_headers({}), language="en"))

        call_keys = dynamodb_mock.batch_get_item.call_args.kwargs["RequestItems"][backend_module.DYNAMODB_TABLE]["Keys"]
        self.assertEqual(call_keys, [{"_id": "a-en"}, {"_id": "b-en"}])
        self.assertEqual([item["dilemma"] for item in result["dilemmas"]], ["A", "B"])


class CreateChallengeTests(unittest.TestCase):
    def _profile_item(self, owner="anon-1"):
        return {
            "publicId": "profile-1",
            "ownerAnonymousUserId": owner,
            "dilemmaBaseIds": ["d1", "d2"],
            "language": "en",
        }

    def test_uses_latest_profile_when_none_specified(self):
        profiles_table = Mock()
        profiles_table.query.return_value = {"Items": [self._profile_item()]}
        challenges_table = Mock()
        participants_table = Mock()
        with (
            patch.object(backend_module, "moral_profiles_table", profiles_table),
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
        ):
            result = asyncio.run(create_challenge(
                CreateChallengeRequest(), request_with_headers({"X-Anonymous-User-Id": "anon-1"}),
            ))

        self.assertIn("challengeToken", result)
        challenge_item = challenges_table.put_item.call_args.kwargs["Item"]
        self.assertEqual(challenge_item["status"], "open")
        self.assertEqual(challenge_item["dilemmaBaseIds"], ["d1", "d2"])
        participant_item = participants_table.put_item.call_args.kwargs["Item"]
        self.assertEqual(participant_item["role"], "creator")
        self.assertEqual(participant_item["expirationTime"], challenge_item["expirationTime"])

    def test_400_when_caller_has_no_profile(self):
        profiles_table = Mock()
        profiles_table.query.return_value = {"Items": []}
        with patch.object(backend_module, "moral_profiles_table", profiles_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(create_challenge(
                    CreateChallengeRequest(), request_with_headers({"X-Anonymous-User-Id": "anon-1"}),
                ))
        self.assertEqual(raised.exception.status_code, 400)

    def test_404_when_specified_profile_is_owned_by_someone_else(self):
        profiles_table = Mock()
        profiles_table.get_item.return_value = {"Item": self._profile_item(owner="someone-else")}
        with patch.object(backend_module, "moral_profiles_table", profiles_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(create_challenge(
                    CreateChallengeRequest(profilePublicId="profile-1"),
                    request_with_headers({"X-Anonymous-User-Id": "anon-1"}),
                ))
        self.assertEqual(raised.exception.status_code, 404)

    def test_cross_device_profile_allowed_when_authenticated_and_claimed(self):
        """TASK-212: a profile created on device A (ownerAnonymousUserId
        'anon-device-a') must still be usable from device B ('anon-device-b')
        when both devices are claimed by the same authenticated account -
        the exact scenario TASK-193's profilePublicId fix was meant to fix,
        which the original owner==anonymous_user_id-only check still broke."""
        profiles_table = Mock()
        profiles_table.get_item.return_value = {"Item": self._profile_item(owner="anon-device-a")}
        profiles_table.query.return_value = {"Items": [{"publicId": "profile-1"}]}
        challenges_table = Mock()
        participants_table = Mock()
        with (
            patch.object(backend_module, "moral_profiles_table", profiles_table),
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "verify_cognito_id_token", return_value={"sub": "user-sub"}),
            patch.object(
                backend_module, "_claimed_anonymous_ids",
                return_value=(["anon-device-a", "anon-device-b"], []),
            ),
        ):
            result = asyncio.run(create_challenge(
                CreateChallengeRequest(profilePublicId="profile-1"),
                request_with_headers({"X-Anonymous-User-Id": "anon-device-b", "Authorization": "Bearer token"}),
            ))
        self.assertIn("challengeToken", result)

    def test_404_when_authenticated_but_profile_not_claimed_by_this_account(self):
        """The broadened cross-device check must stay strict: it only trusts
        _claimed_anonymous_ids, never grants access just because the caller
        happens to be authenticated."""
        profiles_table = Mock()
        profiles_table.get_item.return_value = {"Item": self._profile_item(owner="someone-elses-device")}
        with (
            patch.object(backend_module, "moral_profiles_table", profiles_table),
            patch.object(backend_module, "verify_cognito_id_token", return_value={"sub": "user-sub"}),
            patch.object(backend_module, "_claimed_anonymous_ids", return_value=(["anon-device-b"], [])),
        ):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(create_challenge(
                    CreateChallengeRequest(profilePublicId="profile-1"),
                    request_with_headers({"X-Anonymous-User-Id": "anon-device-b", "Authorization": "Bearer token"}),
                ))
        self.assertEqual(raised.exception.status_code, 404)

    def test_second_challenge_requires_login(self):
        """TASK-136: the first challenge stays anonymous, but owning any
        profile besides the one used for this challenge means it's not the
        caller's first Duel interaction, so it requires an account."""
        profiles_table = Mock()
        profiles_table.get_item.return_value = {"Item": self._profile_item(owner="anon-1")}
        profiles_table.query.return_value = {"Items": [
            {"publicId": "profile-1"}, {"publicId": "profile-from-an-earlier-duel"},
        ]}
        request = request_with_headers({"X-Anonymous-User-Id": "anon-1"})
        with patch.object(backend_module, "moral_profiles_table", profiles_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(create_challenge(
                    CreateChallengeRequest(profilePublicId="profile-1"),
                    request,
                ))
        self.assertEqual(raised.exception.status_code, 401)
        # TASK-140: this is the known, UI-handled login gate, not an
        # operational error - it must be flagged so notify_ops_of_errors
        # skips its ops alert for it.
        self.assertTrue(request.state.expected_business_error)


class OpenChallengeTests(unittest.TestCase):
    def test_teaser_never_includes_dimension_averages(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {
            "challengeToken": "tok", "status": "open", "dilemmaBaseIds": ["d1", "d2"], "language": "en",
        }}
        participants_table = Mock()
        participants_table.get_item.side_effect = [
            {"Item": {
                "challengeToken": "tok", "role": "creator", "profilePublicId": "profile-1",
                "anonymousUserId": "creator-anon",
            }},
            {},
        ]
        profiles_table = Mock()
        profiles_table.get_item.return_value = {"Item": {
            "publicId": "profile-1",
            "dimensionAverages": json.dumps({d: 0.85 for d in SIX_DIMENSIONS}),
        }}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", profiles_table),
        ):
            result = asyncio.run(open_challenge(
                "tok", request_with_headers({"X-Anonymous-User-Id": "viewer-anon"}), language="en",
            ))

        self.assertIn("creatorArchetype", result)
        self.assertNotIn("averages", result["creatorArchetype"])
        self.assertNotIn("dimensionAverages", json.dumps(result))
        self.assertFalse(result["alreadyJoined"])
        self.assertFalse(result["isOwnChallenge"])

    def test_own_challenge_is_flagged(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {
            "challengeToken": "tok", "status": "open", "dilemmaBaseIds": ["d1", "d2"], "language": "en",
        }}
        participants_table = Mock()
        participants_table.get_item.side_effect = [
            {"Item": {
                "challengeToken": "tok", "role": "creator", "profilePublicId": "profile-1",
                "anonymousUserId": "creator-anon",
            }},
            {},
        ]
        profiles_table = Mock()
        profiles_table.get_item.return_value = {"Item": {
            "publicId": "profile-1",
            "dimensionAverages": json.dumps({d: 0.85 for d in SIX_DIMENSIONS}),
        }}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", profiles_table),
        ):
            result = asyncio.run(open_challenge(
                "tok", request_with_headers({"X-Anonymous-User-Id": "creator-anon"}), language="en",
            ))

        self.assertTrue(result["isOwnChallenge"])

    def test_expired_challenge_returns_410(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {
            "challengeToken": "tok", "status": "open", "expirationTime": 1,
        }}
        with patch.object(backend_module, "challenges_table", challenges_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(open_challenge("tok", request_with_headers({"X-Anonymous-User-Id": "anon-1"})))
        self.assertEqual(raised.exception.status_code, 410)

    def test_revoked_challenge_returns_410(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "revoked"}}
        with patch.object(backend_module, "challenges_table", challenges_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(open_challenge("tok", request_with_headers({"X-Anonymous-User-Id": "anon-1"})))
        self.assertEqual(raised.exception.status_code, 410)


class JoinChallengeTests(unittest.TestCase):
    def _open_challenge(self):
        return {"challengeToken": "tok", "status": "open", "dilemmaBaseIds": ["d1"], "language": "en"}

    def test_creator_cannot_join_their_own_challenge(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": self._open_challenge()}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "anon-1", "role": "creator"}}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
        ):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(join_challenge("tok", request_with_headers({"X-Anonymous-User-Id": "anon-1"})))
        self.assertEqual(raised.exception.status_code, 400)

    def test_repeated_join_by_the_same_invitee_is_idempotent(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {**self._open_challenge(), "status": "joined"}}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "someone-else", "role": "creator"}}
        profiles_table = Mock()
        profiles_table.query.return_value = {"Items": []}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", profiles_table),
        ):
            result = asyncio.run(join_challenge("tok", request_with_headers({"X-Anonymous-User-Id": "anon-2"})))
        self.assertEqual(result["dilemmaBaseIds"], ["d1"])

    def test_a_second_distinct_invitee_is_rejected(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": self._open_challenge()}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "someone-else", "role": "creator"}}
        participants_table.put_item.side_effect = conditional_check_failed()
        profiles_table = Mock()
        profiles_table.query.return_value = {"Items": []}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", profiles_table),
        ):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(join_challenge("tok", request_with_headers({"X-Anonymous-User-Id": "anon-3"})))
        self.assertEqual(raised.exception.status_code, 409)

    def test_join_requires_login_when_caller_already_has_a_prior_profile(self):
        """TASK-136: the first challenge/join stays anonymous, but a caller
        who already owns a moral profile from something earlier must sign in
        to join a further one."""
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": self._open_challenge()}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "someone-else", "role": "creator"}}
        profiles_table = Mock()
        profiles_table.query.return_value = {"Items": [{"publicId": "profile-from-a-previous-duel"}]}
        request = request_with_headers({"X-Anonymous-User-Id": "anon-4"})
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", profiles_table),
        ):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(join_challenge("tok", request))
        self.assertEqual(raised.exception.status_code, 401)
        # TASK-140: same known, UI-handled login gate - must not trigger an
        # ops alert email.
        self.assertTrue(request.state.expected_business_error)

    def test_join_allowed_with_a_prior_profile_when_authenticated(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": self._open_challenge()}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "someone-else", "role": "creator"}}
        profiles_table = Mock()
        profiles_table.query.return_value = {"Items": [{"publicId": "profile-from-a-previous-duel"}]}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", profiles_table),
            patch.object(backend_module, "verify_cognito_id_token", return_value={"sub": "user-sub"}),
        ):
            result = asyncio.run(join_challenge("tok", request_with_headers({
                "X-Anonymous-User-Id": "anon-4", "Authorization": "Bearer token",
            })))
        self.assertEqual(result["dilemmaBaseIds"], ["d1"])


class SubmitChallengeTests(unittest.TestCase):
    def test_submit_creates_invitee_profile_and_completes_the_challenge(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {
            "challengeToken": "tok", "status": "joined", "language": "en", "dilemmaBaseIds": ["d1", "d2"],
        }}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "anon-2", "role": "invitee"}}
        profiles_table = Mock()

        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", profiles_table),
            patch.object(backend_module, "_notify_duel_creator_completed"),
        ):
            result = asyncio.run(submit_challenge(
                "tok", SubmitChallengeRequest(answers=answers_payload(0.3)),
                request_with_headers({"X-Anonymous-User-Id": "anon-2"}),
            ))

        self.assertEqual(result["status"], "completed")
        profiles_table.put_item.assert_called_once()
        status_update = challenges_table.update_item.call_args.kwargs
        self.assertEqual(status_update["ExpressionAttributeValues"][":completed"], "completed")

    def test_submit_notifies_the_creator_but_a_push_failure_never_fails_the_submit(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {
            "challengeToken": "tok", "status": "joined", "language": "en", "dilemmaBaseIds": ["d1"],
        }}
        participants_table = Mock()
        participants_table.get_item.side_effect = lambda Key: {"Item": {
            "anonymousUserId": "anon-creator" if Key["role"] == "creator" else "anon-2", "role": Key["role"],
        }}

        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", Mock()),
            patch.object(backend_module, "send_push_notification", side_effect=RuntimeError("push down")) as push,
        ):
            result = asyncio.run(submit_challenge(
                "tok", SubmitChallengeRequest(answers=answers_payload(0.3)),
                request_with_headers({"X-Anonymous-User-Id": "anon-2"}),
            ))

        self.assertEqual(result["status"], "completed")
        push.assert_called_once()
        self.assertEqual(push.call_args.args[1], "anon-creator")
        self.assertEqual(push.call_args.kwargs["trigger"], "duel_completed")
        self.assertIn("/challenge/tok/compare", push.call_args.args[4]["url"])
        self.assertIn("utm_source=push", push.call_args.args[4]["url"])

    def test_creator_notification_uses_the_challenge_language_and_skips_self(self):
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "anon-creator", "role": "creator"}}
        with (
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "send_push_notification") as push,
        ):
            backend_module._notify_duel_creator_completed(request_with_headers({}), "tok", "it", "anon-2")
            self.assertEqual(push.call_args.args[2], "Il tuo Moral Duel è pronto")
            push.reset_mock()
            backend_module._notify_duel_creator_completed(request_with_headers({}), "tok", "xx", "anon-creator")
            push.assert_not_called()

    def test_rejects_submit_from_someone_who_never_joined(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "joined"}}
        participants_table = Mock()
        participants_table.get_item.return_value = {}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
        ):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(submit_challenge(
                    "tok", SubmitChallengeRequest(answers=answers_payload(0.3)),
                    request_with_headers({"X-Anonymous-User-Id": "anon-2"}),
                ))
        self.assertEqual(raised.exception.status_code, 403)

    def test_a_second_submit_is_rejected_as_immutable(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {
            "challengeToken": "tok", "status": "joined", "language": "en",
        }}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "anon-2", "role": "invitee"}}
        participants_table.update_item.side_effect = conditional_check_failed()
        profiles_table = Mock()
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", profiles_table),
        ):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(submit_challenge(
                    "tok", SubmitChallengeRequest(answers=answers_payload(0.3)),
                    request_with_headers({"X-Anonymous-User-Id": "anon-2"}),
                ))
        self.assertEqual(raised.exception.status_code, 409)

    def test_already_completed_challenge_rejects_further_submits(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "completed"}}
        with patch.object(backend_module, "challenges_table", challenges_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(submit_challenge(
                    "tok", SubmitChallengeRequest(answers=answers_payload(0.3)),
                    request_with_headers({"X-Anonymous-User-Id": "anon-2"}),
                ))
        self.assertEqual(raised.exception.status_code, 409)


class CompareChallengeTests(unittest.TestCase):
    def test_returns_409_until_completed(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "joined"}}
        with patch.object(backend_module, "challenges_table", challenges_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(compare_challenge("tok", request_with_headers({})))
        self.assertEqual(raised.exception.status_code, 409)

    def test_symmetric_compatibility_is_included_once_completed(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "completed"}}
        participants_table = Mock()
        participants_table.get_item.side_effect = [
            {"Item": {"role": "creator", "profilePublicId": "profile-creator"}},
            {"Item": {"role": "invitee", "profilePublicId": "profile-invitee"}},
        ]
        profiles_table = Mock()
        profiles_table.get_item.side_effect = [
            {"Item": {"dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS})}},
            {"Item": {"dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS})}},
        ]
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", profiles_table),
        ):
            result = asyncio.run(compare_challenge("tok", request_with_headers({}), language="en"))

        self.assertEqual(result["compatibility"]["overallAgreementPct"], 100.0)
        self.assertIn("archetype", result["creator"])
        self.assertIn("archetype", result["invitee"])
        self.assertFalse(result["pairInsightUnlocked"])
        self.assertNotIn("pairInsight", result)
        self.assertFalse(result["isParticipant"])

    def test_is_participant_true_for_creator_and_invitee(self):
        """TASK-176: the caller's own anonymousUserId, sent via the header
        every screen already includes, marks them as a participant so the
        frontend knows to show the Rematch action."""
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "completed"}}
        profiles_table = Mock()
        profiles_table.get_item.side_effect = [
            {"Item": {"dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS})}},
            {"Item": {"dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS})}},
        ]
        for role in ("creator", "invitee"):
            participants_table = Mock()
            participants_table.get_item.side_effect = [
                {"Item": {"role": "creator", "profilePublicId": "profile-creator", "anonymousUserId": "creator-id"}},
                {"Item": {"role": "invitee", "profilePublicId": "profile-invitee", "anonymousUserId": "invitee-id"}},
            ]
            profiles_table.get_item.side_effect = [
                {"Item": {"dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS})}},
                {"Item": {"dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS})}},
            ]
            with (
                patch.object(backend_module, "challenges_table", challenges_table),
                patch.object(backend_module, "challenge_participants_table", participants_table),
                patch.object(backend_module, "moral_profiles_table", profiles_table),
            ):
                caller_id = "creator-id" if role == "creator" else "invitee-id"
                result = asyncio.run(compare_challenge(
                    "tok", request_with_headers({"X-Anonymous-User-Id": caller_id}), language="en",
                ))
            self.assertTrue(result["isParticipant"], f"expected isParticipant for {role}")

    def test_is_participant_false_for_non_participant_or_missing_header(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "completed"}}
        profiles_table = Mock()
        for headers in ({"X-Anonymous-User-Id": "spectator-id"}, {}):
            participants_table = Mock()
            participants_table.get_item.side_effect = [
                {"Item": {"role": "creator", "profilePublicId": "profile-creator", "anonymousUserId": "creator-id"}},
                {"Item": {"role": "invitee", "profilePublicId": "profile-invitee", "anonymousUserId": "invitee-id"}},
            ]
            profiles_table.get_item.side_effect = [
                {"Item": {"dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS})}},
                {"Item": {"dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS})}},
            ]
            with (
                patch.object(backend_module, "challenges_table", challenges_table),
                patch.object(backend_module, "challenge_participants_table", participants_table),
                patch.object(backend_module, "moral_profiles_table", profiles_table),
            ):
                result = asyncio.run(compare_challenge("tok", request_with_headers(headers), language="en"))
            self.assertFalse(result["isParticipant"], f"expected not participant for headers={headers}")

    def test_pair_insight_unlocked_and_cached_when_authenticated(self):
        """TASK-135: the pair insight is the login incentive - generated
        once for an authenticated caller and cached on the challenge record,
        from only archetype names and aggregate percentages (never raw
        per-dilemma answers, per TASK-39)."""
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "completed"}}
        participants_table = Mock()
        participants_table.get_item.side_effect = [
            {"Item": {"role": "creator", "profilePublicId": "profile-creator"}},
            {"Item": {"role": "invitee", "profilePublicId": "profile-invitee"}},
        ]
        profiles_table = Mock()
        profiles_table.get_item.side_effect = [
            {"Item": {"dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS})}},
            {"Item": {"dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS})}},
        ]
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", profiles_table),
            patch.object(backend_module, "verify_cognito_id_token", return_value={"sub": "user-sub"}),
        ):
            result = asyncio.run(compare_challenge(
                "tok", request_with_headers({"Authorization": "Bearer token"}), language="en",
            ))

        self.assertTrue(result["pairInsightUnlocked"])
        self.assertTrue(result["pairInsight"])
        update_call = challenges_table.update_item.call_args
        self.assertEqual(update_call.kwargs["Key"], {"challengeToken": "tok"})
        self.assertEqual(update_call.kwargs["ExpressionAttributeValues"][":insight"], result["pairInsight"])

    def test_pair_insight_not_regenerated_when_already_cached(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {
            "Item": {"challengeToken": "tok", "status": "completed", "pairInsight": "Already cached."},
        }
        participants_table = Mock()
        participants_table.get_item.side_effect = [
            {"Item": {"role": "creator", "profilePublicId": "profile-creator"}},
            {"Item": {"role": "invitee", "profilePublicId": "profile-invitee"}},
        ]
        profiles_table = Mock()
        profiles_table.get_item.side_effect = [
            {"Item": {"dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS})}},
            {"Item": {"dimensionAverages": json.dumps({d: 0.8 for d in SIX_DIMENSIONS})}},
        ]
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", profiles_table),
            patch.object(backend_module, "verify_cognito_id_token", return_value={"sub": "user-sub"}),
        ):
            result = asyncio.run(compare_challenge(
                "tok", request_with_headers({"Authorization": "Bearer token"}), language="en",
            ))

        self.assertEqual(result["pairInsight"], "Already cached.")
        challenges_table.update_item.assert_not_called()


class RevokeChallengeTests(unittest.TestCase):
    def test_only_the_creator_can_revoke(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "open"}}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "creator-anon"}}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
        ):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(revoke_challenge("tok", request_with_headers({"X-Anonymous-User-Id": "someone-else"})))
        self.assertEqual(raised.exception.status_code, 403)
        challenges_table.update_item.assert_not_called()

    def test_a_completed_challenge_cannot_be_revoked(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "completed"}}
        with patch.object(backend_module, "challenges_table", challenges_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(revoke_challenge("tok", request_with_headers({"X-Anonymous-User-Id": "creator-anon"})))
        self.assertEqual(raised.exception.status_code, 409)

    def test_creator_can_revoke_an_open_challenge(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "open"}}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "creator-anon"}}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
        ):
            result = asyncio.run(revoke_challenge("tok", request_with_headers({"X-Anonymous-User-Id": "creator-anon"})))
        self.assertEqual(result["status"], "revoked")
        update_call = challenges_table.update_item.call_args.kwargs
        self.assertEqual(update_call["ExpressionAttributeValues"][":revoked"], "revoked")

    def test_revoked_challenge_is_rejected_by_open_join_and_submit(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "revoked"}}
        with patch.object(backend_module, "challenges_table", challenges_table):
            with self.assertRaises(HTTPException) as raised_open:
                asyncio.run(open_challenge("tok", request_with_headers({"X-Anonymous-User-Id": "anon-2"})))
            with self.assertRaises(HTTPException) as raised_join:
                asyncio.run(join_challenge("tok", request_with_headers({"X-Anonymous-User-Id": "anon-2"})))
        self.assertEqual(raised_open.exception.status_code, 410)
        self.assertEqual(raised_join.exception.status_code, 410)


class RematchChallengeTests(unittest.TestCase):
    def test_only_a_completed_challenge_can_be_rematched(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "joined"}}
        with patch.object(backend_module, "challenges_table", challenges_table):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(rematch_challenge("tok", request_with_headers({"X-Anonymous-User-Id": "anon-1"})))
        self.assertEqual(raised.exception.status_code, 409)

    def test_non_participant_cannot_rematch(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {"challengeToken": "tok", "status": "completed"}}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "someone-else"}}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
        ):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(rematch_challenge("tok", request_with_headers({"X-Anonymous-User-Id": "anon-9"})))
        self.assertEqual(raised.exception.status_code, 403)

    def test_participant_can_rematch_and_becomes_new_creator(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {
            "challengeToken": "tok", "status": "completed", "dilemmaBaseIds": ["d1"], "language": "en",
        }}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "anon-1", "profilePublicId": "profile-1"}}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "verify_cognito_id_token", return_value={"sub": "user-sub"}),
            patch.object(backend_module, "_notify_duel_rematch"),
        ):
            result = asyncio.run(rematch_challenge("tok", request_with_headers({
                "X-Anonymous-User-Id": "anon-1", "Authorization": "Bearer token",
            })))

        self.assertNotEqual(result["challengeToken"], "tok")
        new_challenge_item = challenges_table.put_item.call_args.kwargs["Item"]
        self.assertEqual(new_challenge_item["rematchOfToken"], "tok")
        new_creator_item = participants_table.put_item.call_args.kwargs["Item"]
        self.assertEqual(new_creator_item["expirationTime"], new_challenge_item["expirationTime"])

    def test_rematch_notifies_only_the_other_participant_with_a_link_to_the_new_challenge(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {
            "challengeToken": "tok", "status": "completed", "dilemmaBaseIds": ["d1"], "language": "en",
        }}
        participants_table = Mock()
        participants_table.get_item.side_effect = lambda Key: {"Item": {
            "anonymousUserId": "anon-creator" if Key["role"] == "creator" else "anon-invitee",
            "profilePublicId": "profile-1",
        }}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "verify_cognito_id_token", return_value={"sub": "user-sub"}),
            patch.object(backend_module, "send_push_notification") as push,
        ):
            result = asyncio.run(rematch_challenge("tok", request_with_headers({
                "X-Anonymous-User-Id": "anon-invitee", "Authorization": "Bearer token",
            })))

        push.assert_called_once()
        self.assertEqual(push.call_args.args[1], "anon-creator")
        self.assertIn(f"/challenge/{result['challengeToken']}?", push.call_args.args[4]["url"])
        self.assertIn("utm_campaign=duel_rematch", push.call_args.args[4]["url"])
        self.assertEqual(push.call_args.kwargs, {"trigger": "duel_rematch", "topic": "duel"})

    def test_a_failing_rematch_push_never_fails_the_rematch(self):
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {
            "challengeToken": "tok", "status": "completed", "dilemmaBaseIds": ["d1"], "language": "en",
        }}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {"anonymousUserId": "anon-1", "profilePublicId": "profile-1"}}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "verify_cognito_id_token", return_value={"sub": "user-sub"}),
            patch.object(backend_module, "send_push_notification", side_effect=RuntimeError("push down")),
        ):
            result = asyncio.run(rematch_challenge("tok", request_with_headers({
                "X-Anonymous-User-Id": "anon-1", "Authorization": "Bearer token",
            })))

        self.assertEqual(result["status"], "open")

    def _guest_rematch(self, request, own_challenge=None, profiles=("profile-guest",)):
        """Rematch asked by "anon-guest", who finished "tok" as the guest.
        Returns the result (or the HTTPException) and the two Duel tables."""
        finished = {"challengeToken": "tok", "status": "completed", "dilemmaBaseIds": ["d1"], "language": "en"}
        challenges_table = Mock()
        challenges_table.get_item.side_effect = lambda Key: (
            {"Item": finished} if Key["challengeToken"] == "tok" else {"Item": own_challenge} if own_challenge else {}
        )
        participants_table = Mock()
        participants_table.get_item.side_effect = lambda Key: {"Item": {
            "role": Key["role"],
            "anonymousUserId": "anon-creator" if Key["role"] == "creator" else "anon-guest",
            "profilePublicId": "profile-creator" if Key["role"] == "creator" else "profile-guest",
        }}
        profiles_table = Mock()
        profiles_table.query.return_value = {"Items": [{"publicId": public_id} for public_id in profiles]}
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
            patch.object(backend_module, "moral_profiles_table", profiles_table),
            patch.object(backend_module, "_notify_duel_rematch"),
        ):
            try:
                result = asyncio.run(rematch_challenge("tok", request))
            except HTTPException as error:
                result = error
        return result, challenges_table, participants_table

    def test_a_first_time_guest_can_send_their_own_link_without_an_account(self):
        """TASK-403: the loop stopped at the login prompt on this step."""
        request = request_with_headers({"X-Anonymous-User-Id": "anon-guest"})
        result, challenges_table, participants_table = self._guest_rematch(request)

        self.assertEqual(result["status"], "open")
        created = challenges_table.put_item.call_args.kwargs["Item"]
        self.assertEqual(created["challengeToken"], result["challengeToken"])
        self.assertEqual(created["creatorProfileId"], "profile-guest")
        self.assertEqual(participants_table.put_item.call_args.kwargs["Item"]["anonymousUserId"], "anon-guest")
        # Neither guessable from the link nor the guest's sibling under it.
        self.assertNotIn(result["challengeToken"], ("tok", backend_module._group_duel_token("tok", "anon-guest")))

    def test_asking_again_returns_the_same_link_and_writes_nothing(self):
        request = request_with_headers({"X-Anonymous-User-Id": "anon-guest"})
        first, _, _ = self._guest_rematch(request)
        again, challenges_table, participants_table = self._guest_rematch(request, own_challenge={
            "challengeToken": first["challengeToken"], "status": "completed", "expirationTime": int(time.time()) + 60,
        })

        self.assertEqual(again["challengeToken"], first["challengeToken"])
        challenges_table.put_item.assert_not_called()
        participants_table.put_item.assert_not_called()

    def test_the_free_link_does_not_come_back_once_it_is_over(self):
        for over in ({"status": "revoked", "expirationTime": int(time.time()) + 60}, {"status": "open", "expirationTime": 1}):
            with self.subTest(over):
                request = request_with_headers({"X-Anonymous-User-Id": "anon-guest"})
                error, challenges_table, _ = self._guest_rematch(request, own_challenge=over)
                self.assertEqual(error.status_code, 401)
                challenges_table.put_item.assert_not_called()

    def test_a_guest_who_already_played_another_duel_needs_an_account(self):
        request = request_with_headers({"X-Anonymous-User-Id": "anon-guest"})
        error, challenges_table, _ = self._guest_rematch(request, profiles=("profile-guest", "profile-older"))
        self.assertEqual(error.status_code, 401)
        self.assertTrue(request.state.expected_business_error)
        challenges_table.put_item.assert_not_called()

    def test_rematch_requires_login_for_the_creator(self):
        """TASK-136: for whoever sent the first link a rematch is a repeat
        Duel interaction, so it requires an account."""
        challenges_table = Mock()
        challenges_table.get_item.return_value = {"Item": {
            "challengeToken": "tok", "status": "completed", "dilemmaBaseIds": ["d1"], "language": "en",
        }}
        participants_table = Mock()
        participants_table.get_item.return_value = {"Item": {
            "role": "creator", "anonymousUserId": "anon-1", "profilePublicId": "profile-1",
        }}
        request = request_with_headers({"X-Anonymous-User-Id": "anon-1"})
        with (
            patch.object(backend_module, "challenges_table", challenges_table),
            patch.object(backend_module, "challenge_participants_table", participants_table),
        ):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(rematch_challenge("tok", request))
        self.assertEqual(raised.exception.status_code, 401)
        # TASK-140: same known, UI-handled login gate as create/join - must
        # not trigger an ops alert email.
        self.assertTrue(request.state.expected_business_error)


class FakeTable:
    """Just enough DynamoDB to play a whole Duel: the key, put conditions,
    update and query expressions the Duel endpoints actually use."""

    def __init__(self, *key_names):
        self.key_names = key_names
        self.rows = {}

    def _key(self, item):
        return tuple(item[name] for name in self.key_names)

    def get_item(self, Key):
        row = self.rows.get(self._key(Key))
        return {"Item": dict(row)} if row else {}

    def put_item(self, Item, ConditionExpression=None, ExpressionAttributeValues=None):
        existing = self.rows.get(self._key(Item))
        if ConditionExpression and existing:
            resumes_own_row = (
                "anonymousUserId = :who" in ConditionExpression
                and existing.get("anonymousUserId") == ExpressionAttributeValues[":who"]
                and "submittedAt" not in existing
            )
            if not resumes_own_row:
                raise conditional_check_failed()
        self.rows[self._key(Item)] = dict(Item)

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues,
                    ExpressionAttributeNames=None, ConditionExpression=None, ReturnValues=None):
        row = self.rows[self._key(Key)]
        if ConditionExpression == "attribute_not_exists(submittedAt)" and "submittedAt" in row:
            raise conditional_check_failed()
        action, assignments = UpdateExpression.split(" ", 1)
        for assignment in assignments.split(", "):
            name, value = assignment.split(" = ") if action == "SET" else assignment.split(" ")
            name = (ExpressionAttributeNames or {}).get(name, name)
            value = ExpressionAttributeValues[value]
            row[name] = value if action == "SET" else row.get(name, 0) + value
        return {"Attributes": dict(row)}

    def delete_item(self, Key):
        self.rows.pop(self._key(Key), None)

    def query(self, ExpressionAttributeValues, **_):
        values = ExpressionAttributeValues
        if ":owner" in values:
            return {"Items": [dict(r) for r in self.rows.values() if r["ownerAnonymousUserId"] == values[":owner"]]}
        return {"Items": [
            dict(row) for row in self.rows.values()
            if row["challengeToken"] == values[":token"] and row["role"].startswith(values.get(":prefix", ""))
        ]}


class GroupDuelTests(unittest.TestCase):
    """TASK-391: one Duel link, played by a whole group."""

    def setUp(self):
        self.challenges = FakeTable("challengeToken")
        self.participants = FakeTable("challengeToken", "role")
        self.profiles = FakeTable("publicId")
        self.tracked = Mock()
        for name, value in {
            "challenges_table": self.challenges,
            "challenge_participants_table": self.participants,
            "moral_profiles_table": self.profiles,
            "_track_duel_event": self.tracked,
            "_notify_duel_creator_completed": Mock(),
            "_write_profile_og_html": Mock(),
        }.items():
            patcher = patch.object(backend_module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        asyncio.run(create_profile(
            CreateProfileRequest(answers=answers_payload(0.8), language="en"), self.caller("creator"),
        ))
        self.link = asyncio.run(create_challenge(CreateChallengeRequest(), self.caller("creator")))["challengeToken"]

    @staticmethod
    def caller(anonymous_id):
        return request_with_headers({"X-Anonymous-User-Id": anonymous_id})

    def open(self, who, token=None):
        return asyncio.run(open_challenge(token or self.link, self.caller(who), language="en"))

    def join(self, who, token=None, group=True):
        return asyncio.run(join_challenge(token or self.link, self.caller(who), group=group))

    def compare(self, who, token):
        return asyncio.run(compare_challenge(token, self.caller(who), language="en"))

    def play(self, who, value):
        token = self.join(who)["challengeToken"]
        asyncio.run(submit_challenge(
            token, SubmitChallengeRequest(answers=answers_payload(value)), self.caller(who),
        ))
        return token

    def test_every_guest_gets_their_own_comparison_with_the_creator(self):
        first, second, third = self.play("g1", 0.2), self.play("g2", 0.8), self.play("g3", 0.5)

        self.assertEqual(first, self.link)
        self.assertEqual(len({first, second, third}), 3)
        agreement = {
            token: self.compare(who, token)["compatibility"]["overallAgreementPct"]
            for who, token in (("g1", first), ("g2", second), ("g3", third))
        }
        self.assertEqual(agreement[second], 100.0)
        self.assertLess(agreement[first], agreement[third])
        self.assertEqual(self.challenges.rows[(self.link,)]["groupGuestCount"], 2)
        for token in (second, third):
            self.assertEqual(
                self.challenges.rows[(token,)]["expirationTime"],
                self.challenges.rows[(self.link,)]["expirationTime"],
            )

    def test_a_later_guest_leaves_the_first_comparison_untouched(self):
        self.play("g1", 0.2)
        before = dict(self.participants.rows[(self.link, "invitee")])
        self.play("g2", 0.8)
        self.assertEqual(self.participants.rows[(self.link, "invitee")], before)
        self.assertEqual(self.challenges.rows[(self.link,)]["status"], "completed")

    def test_creator_sees_the_whole_group_and_guests_only_their_own_position(self):
        tokens = {who: self.play(who, value) for who, value in (("g1", 0.2), ("g2", 0.8), ("g3", 0.5))}

        creator_view = self.compare("creator", self.link)
        self.assertEqual([g["challengeToken"] for g in creator_view["group"]["guests"]],
                         [tokens["g2"], tokens["g3"], tokens["g1"]])
        self.assertEqual([g["isCurrent"] for g in creator_view["group"]["guests"]], [False, False, True])
        self.assertEqual(creator_view["shareToken"], self.link)
        # The creator can send the same link on from any of the comparisons.
        self.assertEqual(self.compare("creator", tokens["g3"])["shareToken"], self.link)

        guest_view = self.compare("g3", tokens["g3"])
        self.assertEqual(guest_view["group"], {"guestCount": 3, "rank": 2})
        self.assertIsNone(guest_view["shareToken"])
        self.assertFalse(guest_view["canJoin"])

        for view in (creator_view, guest_view):
            for private in ("g1", "g2", "g3", "creator-anon", "dimensionAverages", "averages"):
                self.assertNotIn(f'"{private}"', json.dumps(view))

    def test_a_single_guest_has_no_group_to_show(self):
        self.play("g1", 0.2)
        self.assertIsNone(self.compare("creator", self.link)["group"])

    def test_spectator_of_a_comparison_can_play_the_same_creator(self):
        self.play("g1", 0.2)
        second = self.play("g2", 0.8)
        self.assertTrue(self.compare("spectator", second)["canJoin"])
        # A guest's own link leads to the same group, not to a nested one.
        third = self.join("g3", token=second)["challengeToken"]
        self.assertEqual(self.challenges.rows[(third,)]["groupToken"], self.link)

    def test_reopening_the_link_returns_the_same_guest_to_their_own_challenge(self):
        self.play("g1", 0.2)
        self.assertTrue(self.open("g2")["canJoin"])
        self.assertIsNone(self.open("g2")["yourChallengeToken"])

        token = self.join("g2")["challengeToken"]
        again = self.join("g2")
        self.assertEqual(again["challengeToken"], token)
        self.assertIsNone(again["guestNumber"])
        self.assertEqual(self.challenges.rows[(self.link,)]["groupGuestCount"], 1)

        reopened = self.open("g2")
        self.assertEqual(reopened["yourChallengeToken"], token)
        self.assertFalse(reopened["canJoin"])
        self.assertTrue(self.open("g2", token)["canJoin"])
        self.assertIsNone(self.open("g2", token)["yourChallengeToken"])

    def test_a_join_interrupted_before_the_challenge_was_written_can_be_retried(self):
        self.play("g1", 0.2)
        with patch.object(self.challenges, "put_item", side_effect=RuntimeError("timeout")):
            with self.assertRaises(RuntimeError):
                self.join("g2")
        self.assertIsNone(self.open("g2")["yourChallengeToken"])
        self.assertEqual(self.join("g2")["guestNumber"], 2)

    def test_creator_and_first_guest_see_no_second_seat_on_the_link(self):
        self.play("g1", 0.2)
        for who in ("creator", "g1"):
            opened = self.open(who)
            self.assertFalse(opened["canJoin"], who)
            self.assertIsNone(opened["yourChallengeToken"], who)
        with self.assertRaises(HTTPException) as raised:
            self.join("creator")
        self.assertEqual(raised.exception.status_code, 400)

    def test_an_app_that_does_not_ask_for_a_group_is_still_rejected_up_front(self):
        """Android up to 1.14.0 keeps using the link's token after joining, so
        a sibling would make it fail only after five answers."""
        self.join("g1")
        with self.assertRaises(HTTPException) as raised:
            self.join("g2", group=False)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(len(self.challenges.rows), 1)

    def test_login_rule_applies_to_group_guests_too(self):
        self.play("g1", 0.2)
        asyncio.run(create_profile(
            CreateProfileRequest(answers=answers_payload(0.4), language="en"), self.caller("g2"),
        ))
        with self.assertRaises(HTTPException) as raised:
            self.join("g2")
        self.assertEqual(raised.exception.status_code, 401)

    def test_a_link_stops_at_the_guest_cap(self):
        self.play("g1", 0.2)
        self.challenges.rows[(self.link,)]["groupGuestCount"] = backend_module.GROUP_DUEL_MAX_GUESTS - 1
        self.assertFalse(self.open("late")["canJoin"])
        request = self.caller("late")
        with self.assertRaises(HTTPException) as raised:
            asyncio.run(join_challenge(self.link, request, group=True))
        self.assertEqual((raised.exception.status_code, raised.exception.detail), (409, "challenge_full"))
        self.assertTrue(request.state.expected_business_error)
        self.assertIsNone(self.compare("creator", self.link)["shareToken"])

    def test_an_expired_link_takes_no_more_guests(self):
        self.play("g1", 0.2)
        second = self.play("g2", 0.8)
        self.challenges.rows[(self.link,)]["expirationTime"] = 1
        with self.assertRaises(HTTPException) as raised:
            self.join("g3", token=second)
        self.assertEqual(raised.exception.status_code, 410)
        self.assertFalse(self.compare("spectator", second)["canJoin"])

    def test_joins_are_counted_by_position_without_any_token(self):
        self.play("g1", 0.2)
        self.play("g2", 0.8)
        self.join("g3")
        joins = [call.args[2] for call in self.tracked.call_args_list if call.args[1] == "challenge_joined"]
        self.assertEqual(joins, [{"guest_number": 1}, {"guest_number": 2}, {"guest_number": 3}])

    def test_deleting_a_guest_removes_their_result_from_the_group(self):
        self.play("g1", 0.2)
        second = self.play("g2", 0.8)
        own_rows = [row for row in self.participants.rows.values() if row.get("anonymousUserId") == "g2"]
        with patch.object(backend_module, "_remove_rematch_references"):
            backend_module._delete_duel_data(own_rows)
        self.assertNotIn((second,), self.challenges.rows)
        self.assertFalse([key for key in self.participants.rows if second in key[0] or second in key[1]])
        self.assertIsNone(self.compare("creator", self.link)["group"])
        self.assertEqual(self.compare("g1", self.link)["invitee"]["archetype"]["name"],
                         self.compare("creator", self.link)["invitee"]["archetype"]["name"])


if __name__ == "__main__":
    unittest.main()
