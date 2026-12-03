"""Entry point for ``python -m link_lyrebird`` and for the frozen executable.

The import is absolute because the freezing tool runs this file as a script,
outside the package.
"""

from multiprocessing import freeze_support

from link_lyrebird.cli.main import main

if __name__ == "__main__":
    # In the frozen executable a worker process is this executable started again;
    # this call turns it into the worker. It does nothing otherwise.
    freeze_support()
    raise SystemExit(main())
