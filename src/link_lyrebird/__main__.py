"""Entry point for ``python -m link_lyrebird`` and for the frozen executable.

The import is absolute because the freezing tool runs this file as a script,
outside the package.
"""

from link_lyrebird.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
