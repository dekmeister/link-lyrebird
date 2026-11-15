"""Root conftest: loads the project plugin and pytester.

At the repository root so that the plugin's command-line options are registered
however pytest is invoked.
"""

pytest_plugins = ["rflink_pytest_plugin", "pytester"]
