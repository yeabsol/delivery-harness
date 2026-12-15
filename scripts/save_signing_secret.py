"""Store the signing secret that Sim Hours shows once when an endpoint is registered.

    python scripts/save_signing_secret.py

Paste it when asked. Nothing appears on the screen, and it is not kept in the command history.
The running harness reads the file at its next request, so no restart is needed.
"""

import base64
import binascii
import getpass
import sys
from pathlib import Path

TARGET = Path(__file__).parent.parent / "secrets" / "registration_secret"


def problem(secret: str) -> str | None:
    if not secret.startswith("whsec_"):
        return "it does not start with whsec_ (a relay key starts with swrelay and belongs to the other transport)"
    try:
        key = base64.b64decode(secret.removeprefix("whsec_"), validate=True)
    except (binascii.Error, ValueError):
        return "it is incomplete or has extra characters"
    return None if len(key) >= 16 else "it is too short"


def main() -> int:
    secret = getpass.getpass("Paste the whsec_ secret and press Enter (nothing will be shown): ").strip()
    if why := problem(secret):
        print(f"Not saved: {why}.")
        return 1
    TARGET.parent.mkdir(exist_ok=True)
    TARGET.write_text(secret + "\n", encoding="utf-8", newline="\n")
    print("Saved. Next: press Check health in Sim Hours.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
