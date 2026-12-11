"""
Entry point for the Riemann application.
Allows the package to be executed directly using `python -m riemann`.
"""

import os
import sys


def main():
    if sys.platform.startswith("linux"):
        from . import startup

        if not os.environ.get(startup.TOKEN_ENV):
            return startup.supervise(
                [sys.executable, "-m", "riemann"], sys.argv[1:], startup.source_requirements(), "source"
            )
        startup.begin_child()

    from .app import run

    run()


if __name__ == "__main__":
    sys.exit(main())
