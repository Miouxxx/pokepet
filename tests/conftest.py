"""Pytest fixtures providing a self-contained synthetic PokemonIndex without local SpriteCollab."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pokepet.index import PokemonIndex
from tests.synthetic_index import build_synthetic_index


@pytest.fixture(scope="session")
def synthetic_index_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build a synthetic index.json + sprite sheets in a session temporary directory."""
    root = tmp_path_factory.mktemp("pokepet_synthetic_index")
    return build_synthetic_index(root)


@pytest.fixture(scope="session")
def synthetic_index(synthetic_index_path: Path) -> PokemonIndex:
    """Return a PokemonIndex loaded from the synthetic temporary index.json."""
    return PokemonIndex(synthetic_index_path)
