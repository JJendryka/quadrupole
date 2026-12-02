"""Allow ``python -m quadrupole`` to launch the application."""

import sys

from quadrupole.main import main

if __name__ == "__main__":
    sys.exit(main())
