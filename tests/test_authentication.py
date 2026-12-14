import asyncio
import base64
import hashlib
import hmac
import json
import time
from pathlib import Path

import pytest
from support import Harness, Running, Settings, free_port, make_secret, running, signed_headers, wait_http

BODY = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "describe", "arguments": {}}}).encode()


def status_of(tmp_path, build, body=BODY, **send):
    async def go():
        async with running(tmp_path) as r:
            return (await r.raw(body, build(r.secret), **send)).status_code
    return asyncio.run(go())


def test_signature_matches_the_tutors_formula(tmp_path):
    """Computed by hand from the clarification, so the library is checked and not trusted."""
    def by_hand(secret):
        stamp = str(int(time.time()))
        key = base64.b64decode(secret.removeprefix("whsec_"))
        mac = hmac.new(key, f"msg_1.{stamp}.".encode() + BODY, hashlib.sha256).digest()
        return {"webhook-id": "msg_1", "webhook-timestamp": stamp,
                "webhook-signature": "v1," + base64.b64encode(mac).decode()}
    assert status_of(tmp_path, by_hand) == 200


def test_valid_request_needs_no_bearer_token_or_legacy_header(tmp_path):
    assert status_of(tmp_path, lambda s: signed_headers(s, BODY)) == 200


def test_wrong_secret_is_refused(tmp_path):
    assert status_of(tmp_path, lambda s: signed_headers(make_secret(), BODY)) == 401


def test_changed_body_is_refused(tmp_path):
    changed = BODY.replace(b"describe", b"deliver_")
    assert status_of(tmp_path, lambda s: signed_headers(s, BODY), body=changed) == 401


def test_changed_whitespace_is_refused(tmp_path):
    """The signature covers raw bytes, not the JSON meaning."""
    assert status_of(tmp_path, lambda s: signed_headers(s, BODY), body=BODY + b" ") == 401


@pytest.mark.parametrize("missing", ["webhook-id", "webhook-timestamp", "webhook-signature"])
def test_missing_header_is_refused(tmp_path, missing):
    assert status_of(tmp_path, lambda s: {k: v for k, v in signed_headers(s, BODY).items() if k != missing}) == 401


def test_bearer_token_alone_is_refused(tmp_path):
    assert status_of(tmp_path, lambda s: {"authorization": f"Bearer {s}"}) == 401


@pytest.mark.parametrize("offset,expected", [(-310, 401), (310, 401), (-290, 200), (290, 200)])
def test_timestamp_limit_is_300_seconds(tmp_path, offset, expected):
    assert status_of(tmp_path, lambda s: signed_headers(s, BODY, at=time.time() + offset)) == expected


@pytest.mark.parametrize("stamp", ["", "abc", "1.5", "nan", "-1", "9" * 30])
def test_malformed_timestamp_is_refused(tmp_path, stamp):
    assert status_of(tmp_path, lambda s: signed_headers(s, BODY) | {"webhook-timestamp": stamp}) == 401


def test_fractional_timestamp_is_refused_even_if_the_library_would_accept_it(tmp_path):
    def fractional(secret):
        headers = signed_headers(secret, BODY)
        return headers | {"webhook-timestamp": headers["webhook-timestamp"] + ".9"}
    assert status_of(tmp_path, fractional) == 401


@pytest.mark.parametrize("method,path", [("GET", "/mcp"), ("DELETE", "/mcp"), ("POST", "/mcp/"), ("POST", "/other")])
def test_every_method_and_path_needs_a_signature(tmp_path, method, path):
    assert status_of(tmp_path, lambda s: {}, method=method, path=path) == 401


def test_repeated_webhook_id_is_refused_and_survives_restart(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            headers = signed_headers(r.secret, BODY)
            first, second = await r.raw(BODY, headers), await r.raw(BODY, headers)
            secret = r.secret
        async with running(tmp_path, secret) as r:
            return first.status_code, second.status_code, (await r.raw(BODY, headers)).status_code
    assert asyncio.run(go()) == (200, 409, 409)


def test_only_one_of_many_simultaneous_repeats_is_accepted(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            headers = signed_headers(r.secret, BODY)
            answers = await asyncio.gather(*(r.raw(BODY, headers) for _ in range(20)))
            return sorted(a.status_code for a in answers)
    assert asyncio.run(go()) == [200] + [409] * 19


def test_a_forged_request_does_not_use_up_the_id(tmp_path):
    async def go():
        async with running(tmp_path) as r:
            good = signed_headers(r.secret, BODY)
            forged = await r.raw(BODY, good | {"webhook-signature": "v1,AAAA"})
            return forged.status_code, (await r.raw(BODY, good)).status_code
    assert asyncio.run(go()) == (401, 200)


def test_no_secret_means_closed_and_a_later_secret_file_opens_it(tmp_path):
    async def go():
        file = Path(tmp_path) / "registration_secret"
        harness = Harness(Settings(port=free_port(), workdir=Path(tmp_path), registration_secret_file=file))
        task = asyncio.create_task(harness.serve())
        secret = make_secret()
        r = Running(harness, secret)
        await wait_http(r.url.replace("/mcp", "/healthz"))
        before = (await r.raw(BODY, signed_headers(secret, BODY))).status_code
        file.write_text(secret + "\n")
        after = (await r.raw(BODY, signed_headers(secret, BODY))).status_code
        harness.server.should_exit = True
        await task
        return before, after
    assert asyncio.run(go()) == (503, 200)


def test_oversized_body_is_refused(tmp_path):
    big = b"x" * (4 * 1024 * 1024 + 1)
    assert status_of(tmp_path, lambda s: signed_headers(s, big), body=big) == 413
