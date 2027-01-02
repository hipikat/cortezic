"""Smoke tests for the development workspace."""

from importlib import import_module

import pytest


@pytest.mark.parametrize("name", ["cortez", "cortez_code", "cortez_tui"])
def test_workspace_import(name: str) -> None:
    import_module(name)
