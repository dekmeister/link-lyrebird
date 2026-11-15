"""Entry point for ``python -m rflink`` and for the frozen executable.

The import is absolute because the freezing tool runs this file as a script,
outside the package.
"""

from rflink.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
