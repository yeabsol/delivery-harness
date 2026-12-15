"""Store the credential that Sim Hours shows once when an endpoint is registered.

    python scripts/save_signing_secret.py

Takes the signing secret of an HTTPS endpoint (whsec_...) or the key of a Relay endpoint (swrelay.v1....),
and stores each in its own file. Paste it when asked. Nothing appears on the screen, and it is not kept in
the command history. The running harness picks it up by itself, so no restart is needed.
"""

import base64
import binascii
import getpass
import re
import sys
from pathlib import Path

FOLDER = Path(__file__).parent.parent / "secrets"


def check(secret: str) -> tuple[str | None, str]:
    """The file it belongs in, or None and the reason."""
    if secret.startswith("swrelay.v1."):
        rest = secret.removeprefix("swrelay.v1.")
        return ("relay_key", "") if re.fullmatch(r"[A-Za-z0-9._~+/=-]{16,}", rest) else (None, "the key is incomplete or has extra characters")
    if not secret.startswith("whsec_"):
        return None, "it starts with neither swrelay.v1. nor whsec_"
    try:
        key = base64.b64decode(secret.removeprefix("whsec_"), validate=True)
    except (binascii.Error, ValueError):
        return None, "the secret is incomplete or has extra characters"
    return ("registration_secret", "") if len(key) >= 16 else (None, "the secret is too short")


def main() -> int:
    secret = getpass.getpass("Paste the key or secret and press Enter (nothing will be shown): ").strip()
    name, why = check(secret)
    if name is None:
        print(f"Not saved: {why}.")
        return 1
    FOLDER.mkdir(exist_ok=True)
    (FOLDER / name).write_text(secret + "\n", encoding="utf-8", newline="\n")
    print(f"Saved the {'Relay key' if name == 'relay_key' else 'HTTPS signing secret'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
