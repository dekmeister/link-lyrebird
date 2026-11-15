"""The resource helper (CLAUDE.md rule 13)."""

import pytest

from link_lyrebird.resources import ResourceError, native_library


@pytest.mark.unit
def test_missing_native_library_names_the_build_command() -> None:
    with pytest.raises(ResourceError, match=r"tools/build_p528\.py"):
        native_library("no-such-library.so")
