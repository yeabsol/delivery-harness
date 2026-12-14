import asyncio
import logging

from .config import Settings
from .redact import configure_logging
from .server import Harness


def main() -> None:
    settings = Settings.from_env()
    configure_logging(settings.log_level)
    if not settings.current_registration_secret():
        logging.getLogger(__name__).warning("no registration secret yet: every MCP call is refused until one is set")
    asyncio.run(Harness(settings).serve())


if __name__ == "__main__":
    main()
