"""Signed MCP calls to the public address from another network, with the secret staying on this computer.

Connect a phone by USB, share its mobile data, then run on Windows (standard library only):

    python scripts/verify_external_signed.py https://<address> [minutes to wait for the phone]

The calls leave through the phone's connection. The tunnel's own request log then shows whether they
really arrived from a different public address than this computer's usual one. Addresses are not recorded.
"""

import base64
import hashlib
import hmac
import http.client
import json
import ssl
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).parent.parent
CONNECTIONS = """Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway } | ForEach-Object {
 $a = Get-NetAdapter -InterfaceIndex $_.InterfaceIndex;
 [pscustomobject]@{ name = $a.InterfaceDescription; wifi = ($a.PhysicalMediaType -match '802.11'); ip = @($_.IPv4Address.IPAddress)[0] } }
 | ConvertTo-Json -Compress"""
READ_LOG = """
import json, sys, urllib.request
wanted = json.loads(sys.argv[1]); found = {}
for r in json.load(urllib.request.urlopen("http://127.0.0.1:4040/api/requests/http?limit=500"))["requests"]:
    h = {k.lower(): v[0] for k, v in r["request"]["headers"].items()}
    if h.get("webhook-id") in wanted: found[h["webhook-id"]] = [h.get("x-forwarded-for"), r["response"]["status_code"]]
print(json.dumps(found))
"""


def connections() -> list[dict]:
    command = CONNECTIONS.replace("\n", " ")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True).stdout.strip()
    found = json.loads(out) if out else []
    return found if isinstance(found, list) else [found]


def body(method: str, **params) -> bytes:
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()


def signed(secret: str, data: bytes) -> dict[str, str]:
    message_id, at = f"msg_{uuid.uuid4().hex}", str(int(time.time()))
    key = base64.b64decode(secret.removeprefix("whsec_"))
    mac = hmac.new(key, f"{message_id}.{at}.".encode() + data, hashlib.sha256).digest()
    return {"webhook-id": message_id, "webhook-timestamp": at, "webhook-signature": "v1," + base64.b64encode(mac).decode()}


def post(address: str, source_ip: str, data: bytes, headers: dict[str, str]) -> tuple[int, dict]:
    connection = http.client.HTTPSConnection(urlsplit(address).hostname, timeout=40, source_address=(source_ip, 0),
                                             context=ssl.create_default_context())
    connection.request("POST", "/mcp", data, {"content-type": "application/json", "user-agent": "harness-external-check",
                                              "accept": "application/json, text/event-stream"} | headers)
    answer = connection.getresponse()
    text = answer.read()
    connection.close()
    return answer.status, json.loads(text) if text.startswith(b"{") else {}


def main(address: str, wait_minutes: float) -> dict:
    report = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "address": address}
    usual = next(c for c in connections() if c["wifi"])
    stop_at, phone = time.monotonic() + wait_minutes * 60, None
    while phone is None:
        phone = next((c for c in connections() if not c["wifi"]), None)
        if phone is None:
            if time.monotonic() > stop_at:
                return report | {"result": "BLOCKED", "reason": "no second internet connection was found"}
            time.sleep(5)
    time.sleep(5)  # let the new connection settle
    report |= {"usual connection": usual["name"], "outside connection": phone["name"]}
    secret = (ROOT / "secrets" / "registration_secret").read_text().strip()
    describe = body("tools/call", name="describe", arguments={})
    tools = body("tools/list")
    control, first, listing = signed(secret, describe), signed(secret, describe), signed(secret, tools)
    forged = signed(secret, describe) | {"webhook-signature": "v1," + base64.b64encode(bytes(32)).decode()}
    checks = {"control call over the usual connection is 200": post(address, usual["ip"], describe, control)[0] == 200}
    started = time.monotonic()
    status, answer = post(address, phone["ip"], describe, first)
    report["describe_seconds"] = round(time.monotonic() - started, 2)
    report["describe"] = answer.get("result", {}).get("structuredContent")
    checks["signed describe is 200"] = status == 200 and (report["describe"] or {}).get("contract_version") == "1"
    status, answer = post(address, phone["ip"], tools, listing)
    report["tools"] = sorted(t["name"] for t in answer.get("result", {}).get("tools", []))
    checks["signed tools/list shows the four tools"] = status == 200 and report["tools"] == [
        "deliver", "describe", "order_status", "submit_order"]
    checks["the same signed call again is 409"] = post(address, phone["ip"], describe, first)[0] == 409
    checks["a forged signature is 401"] = post(address, phone["ip"], describe, forged)[0] == 401
    checks["no signature is 401"] = post(address, phone["ip"], describe, {})[0] == 401

    ids = [h["webhook-id"] for h in (control, first, listing)]
    log = json.loads(subprocess.run(
        ["docker", "run", "--rm", "--network", "container:trp2-week2-tunnel-1", "--entrypoint", "python", "trp2-harness:m1",
         "-c", READ_LOG, json.dumps(ids)], capture_output=True, text=True, check=True).stdout)
    origin = [log.get(i, [None])[0] for i in ids]
    checks["the tunnel saw them arrive from another public address"] = \
        all(origin) and origin[0] not in origin[1:] and origin[1] == origin[2]
    return report | {"checks": checks, "result": "PASS" if all(checks.values()) else "FAIL"}


if __name__ == "__main__":
    result = main(sys.argv[1].rstrip("/"), float(sys.argv[2]) if len(sys.argv) > 2 else 0)
    print(json.dumps(result, indent=2))
    sys.exit(result["result"] != "PASS")
