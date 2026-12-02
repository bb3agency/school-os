"""An operator lost the phone and the recovery codes, and there are not two other platform owners
who could help in the console (ADR-0030 D7.7; FR-ACC-085).

    python -m app.identity.recover_operator --email founder@example.com

Run it in the admin shell of the api container, by somebody with production access, after checking
the person face to face or by video (docs/10 §11.4). It removes their authenticator and recovery
codes and ends their sessions; they sign in with their password and set up a new authenticator. A
forgotten password is another thing: "Forgot your password?" sends a link to their e-mail. Refused
when two other platform owners are active. Recorded in the platform's audit chain.

Exit codes: 0 done, 1 refused.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from app.core.errors import DomainError
from app.platform import service as control_plane


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.identity.recover_operator",
        description="Remove the lost authenticator of a SchoolOS operator.",
    )
    parser.add_argument("--email", required=True, help="the address they sign in with")
    args = parser.parse_args(argv)
    try:
        control_plane.recover_operator(args.email.strip())
    except DomainError as exc:
        sys.stderr.write(f"refused: {exc.detail or exc.title} ({exc.code})\n")
        return 1
    sys.stdout.write("Done. They sign in with their password and set up a new authenticator app.\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
