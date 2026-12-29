"""Safety check for browser tests run from a reused Python process."""

import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from isolated_storage import fresh_storage


def test_cached_database_is_never_modified(tmp_path):
    previous = tmp_path / "previous.db"
    previous.write_bytes(b"preserve")
    module = SimpleNamespace(DB=previous, DEMO=True, setup=Mock())
    with (
        patch.dict(os.environ),
        patch.dict(sys.modules, storage=module),
        pytest.raises(RuntimeError, match="outside"),
    ):
        fresh_storage(tmp_path)
    module.setup.assert_not_called()
    assert previous.read_bytes() == b"preserve"


def test_reused_test_paths_are_rejected(tmp_path):
    (tmp_path / "travel.db").touch()
    with pytest.raises(RuntimeError, match="fresh"):
        fresh_storage(tmp_path)
