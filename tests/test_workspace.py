"""Smoke tests for the development workspace."""

import sys
import sysconfig
from importlib import import_module


def test_free_threaded_imports() -> None:
    assert sysconfig.get_config_var("Py_GIL_DISABLED") == 1, "Use free-threaded CPython"
    assert not sys._is_gil_enabled(), "The GIL was already enabled at startup"
    for name in ("cortez", "cortez_code", "cortez_tui"):
        import_module(name)
        assert not sys._is_gil_enabled(), f"Importing {name} enabled the GIL"
