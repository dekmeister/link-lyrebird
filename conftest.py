"""Root conftest: loads the project plugin and pytester.

At the repository root so that the plugin's command-line options are registered
however pytest is invoked.
"""

pytest_plugins = ["lyrebird_pytest_plugin", "pytester"]
