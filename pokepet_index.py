#!/usr/bin/env python3
"""Backward-compatible shim re-exporting pokepet.index."""

from pokepet.index import (  # noqa: F401
    DEDUP_STRIP_TOKENS,
    DEFAULT_SHINY_RATE,
    INDEX_PATH,
    PokemonIndex,
    dedup_key_str,
    entry_has_real_attack,
    entry_has_real_walk,
    get_dedup_key,
    is_well_animated,
    normalize_form_for_dedup,
)
