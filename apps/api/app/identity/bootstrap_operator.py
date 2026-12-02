"""The first operator of a new control plane (ADR-0080 decision 13; FR-ACC-080).

    python -m app.identity.bootstrap_operator --email founder@example.com --name "Founder Name"

Run it once, in the admin shell of the api container (docs/10 §8). It adds the operator as platform
owner and prints **one set-up link**, which works once, for 72 hours: open it in your own browser,
choose a password and set up the authenticator app, and you are signed in to the operator console.
Every later operator is invited there.

Run again before the link was used, it prints a new link and the old one stops working. It refuses
once a platform owner can sign in, and has no option to skip that. The link is a password: do not
paste it into a ticket or a chat. Recorded in the platform's audit chain.

Exit codes: 0 done, 1 refused, 2 wrong input.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from pydantic import ValidationError

from app.core.errors import DomainError
from app.platform import service as control_plane


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.identity.bootstrap_operator",
        description="Add the first SchoolOS operator and print one set-up link.",
    )
    parser.add_argument("--email", required=True, help="the address they will sign in with")
    parser.add_argument("--name", required=True, help="their name, as other operators will see it")
    args = parser.parse_args(argv)
    try:
        url, until = control_plane.first_owner_link(email=args.email, display_name=args.name)
    except ValidationError:
        sys.stderr.write("refused: not a usable e-mail address or name\n")
        return 2
    except DomainError as exc:
        sys.stderr.write(f"refused: {exc.detail or exc.title} ({exc.code})\n")
        return 1
    sys.stderr.write(
        f"Open this link in your own browser before {until:%d %b %Y %H:%M} UTC. It works once and "
        "is shown only now:\n"
    )
    sys.stdout.write(f"{url}\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
