"""Allow ``python -m almanac``."""
from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
