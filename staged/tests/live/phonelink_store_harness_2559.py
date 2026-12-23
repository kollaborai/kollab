"""Run the existing scratch PhoneLink relay and host with the built store app."""

import asyncio
import sys
from pathlib import Path

import phonelink_harness


def main() -> None:
    app_dist = Path(sys.argv[1])
    relay_port = int(sys.argv[2])
    control_port = int(sys.argv[3])
    scratch = Path(sys.argv[4])
    phonelink_harness.DIST = app_dist
    asyncio.run(phonelink_harness.main(relay_port, control_port, scratch))


if __name__ == "__main__":
    main()
