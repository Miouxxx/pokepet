"""Shared index loading, FR/EN lookup, fuzzy search (#66), deduplication, and random selection."""

from __future__ import annotations

import difflib
import json
import random
import re
import unicodedata
from pathlib import Path
from typing import Any

from . import INDEX_PATH

DEFAULT_SHINY_RATE = 0.1
DEDUP_STRIP_TOKENS = frozenset({"shiny", "altcolor", "male", "female"})


def strip_accents(text: str) -> str:
    text = text.replace("œ", "oe").replace("Œ", "oe").replace("æ", "ae").replace("Æ", "ae")
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", strip_accents(text).lower()).strip()


def normalize_form_for_dedup(form: str) -> str:
    """Normalize a form label while stripping shiny/altcolor/gender cosmetic qualifiers."""
    tokens = [t for t in _norm(form).split() if t not in DEDUP_STRIP_TOKENS]
    return " ".join(tokens)


def get_dedup_key(entry: dict[str, Any]) -> tuple[int, str]:
    """Canonical deduplication key (pokedex_number, normalized_form) ignoring shiny/altcolor/gender."""
    return (int(entry["dex"]), normalize_form_for_dedup(str(entry.get("form") or "")))


def dedup_key_str(entry_or_key: dict[str, Any] | tuple[int, str]) -> str:
    dex, form = entry_or_key if isinstance(entry_or_key, tuple) else get_dedup_key(entry_or_key)
    return f"{dex:04d}:{form}"


def parse_dedup_key_str(raw: str) -> tuple[int, str] | None:
    if ":" not in raw:
        return None
    dex_s, form = raw.split(":", 1)
    if not dex_s.isdigit():
        return None
    return (int(dex_s), form)


def entry_has_real_walk(entry: dict[str, Any]) -> bool:
    """True iff the entry has a native Walk animation with at least 2 playable frames."""
    if "has_real_walk" in entry:
        return bool(entry["has_real_walk"])
    return bool(entry.get("has_walk")) and int(entry.get("walk_frames", 2)) >= 2


def entry_has_real_attack(entry: dict[str, Any]) -> bool:
    """True iff the entry has at least one offensive animation other than Rotate alone."""
    if "has_real_attack" in entry:
        return bool(entry["has_real_attack"])
    return any(a != "Rotate" for a in (entry.get("attack_anims") or []))


def is_well_animated(entry: dict[str, Any]) -> bool:
    """True iff the entry has both a real multi-frame Walk and a real non-Rotate attack."""
    return entry_has_real_walk(entry) and entry_has_real_attack(entry)


def format_bilingual_name(entry: dict[str, Any]) -> str:
    en = str(entry.get("display_name") or entry.get("name") or "")
    fr = str(entry.get("display_name_fr") or entry.get("name_fr") or "")
    if fr and _norm(fr) != _norm(en):
        return f"{fr} / {en}"
    return en


class PokemonIndex:
    def __init__(self, index_path: Path | None = None) -> None:
        resolved_path = INDEX_PATH if index_path is None else Path(index_path)
        if not resolved_path.is_file():
            raise FileNotFoundError(
                f"Index introuvable ({resolved_path}). Exécutez build_index.py d'abord."
            )
        with resolved_path.open("r", encoding="utf-8") as f:
            data = json.load(f)

        self.sprite_root = Path(data["sprite_root"])
        self.stats: dict[str, Any] = data["stats"]
        self.entries: list[dict[str, Any]] = data["pokemon"]

        self._by_id: dict[str, dict[str, Any]] = {}
        self._base_by_dex: dict[int, dict[str, Any]] = {}
        self._base_by_name: dict[str, dict[str, Any]] = {}
        self._by_display_norm: dict[str, dict[str, Any]] = {}
        self._shinies_by_key: dict[tuple[int, str], list[dict[str, Any]]] = {}
        self._shiny_variant_cache: dict[tuple[str, bool], dict[str, Any] | None] = {}
        self._canonical_complete: dict[tuple[int, str], dict[str, Any]] = {}
        self._canonical_all: dict[tuple[int, str], dict[str, Any]] = {}

        for entry in self.entries:
            self._by_id[entry["id"]] = entry
            for field in ("display_name", "display_name_fr"):
                val = entry.get(field)
                if val:
                    d_norm = _norm(str(val))
                    if d_norm and (d_norm not in self._by_display_norm or entry["is_base"]):
                        self._by_display_norm[d_norm] = entry
            if entry["is_base"]:
                self._base_by_dex[entry["dex"]] = entry
                for field in ("name", "name_fr"):
                    val = entry.get(field)
                    if val:
                        self._base_by_name[_norm(str(val))] = entry
            dkey = get_dedup_key(entry)
            if entry.get("is_shiny"):
                self._shinies_by_key.setdefault(dkey, []).append(entry)
            else:
                self._register_canonical(self._canonical_all, dkey, entry)
                if entry_has_real_walk(entry):
                    self._register_canonical(self._canonical_complete, dkey, entry)

    @staticmethod
    def _canonical_rank(entry: dict[str, Any]) -> tuple[int, int, int, int, int, int, str]:
        form_tokens = set(_norm(str(entry.get("form") or "")).split())
        return (
            0 if entry_has_real_walk(entry) else 1,
            0 if is_well_animated(entry) else 1,
            0 if entry.get("is_base") else 1,
            1 if "altcolor" in form_tokens else 0,
            1 if entry.get("is_female") or "female" in form_tokens or "male" in form_tokens else 0,
            len(str(entry.get("form") or "")),
            str(entry["id"]),
        )

    def _register_canonical(
        self,
        table: dict[tuple[int, str], dict[str, Any]],
        dkey: tuple[int, str],
        entry: dict[str, Any],
    ) -> None:
        existing = table.get(dkey)
        if existing is None or self._canonical_rank(entry) < self._canonical_rank(existing):
            table[dkey] = entry

    def get_dedup_key(self, entry_or_query: dict[str, Any] | str) -> tuple[int, str]:
        """Return canonical (dex, normalized_form) key for an entry dict or resolvable query."""
        if isinstance(entry_or_query, dict):
            return get_dedup_key(entry_or_query)
        resolved = self.resolve(entry_or_query)
        if resolved is None:
            raise ValueError(f"Pokémon introuvable dans l'index : {entry_or_query}")
        return get_dedup_key(resolved)

    def sprite_dir(self, entry: dict[str, Any]) -> Path:
        if entry.get("custom_dir"):
            return Path(entry["custom_dir"])
        return self.sprite_root / entry["rel_path"]

    def get_by_dex(self, dex: int) -> dict[str, Any] | None:
        return self._base_by_dex.get(dex)

    def all_forms_for_dex(self, dex: int) -> list[dict[str, Any]]:
        return [e for e in self.entries if e["dex"] == dex]

    def _entry_search_norms(self, e: dict[str, Any]) -> tuple[str, str, str, str]:
        d_en = _norm(str(e.get("display_name") or ""))
        d_fr = _norm(str(e.get("display_name_fr") or ""))
        n_en = _norm(str(e.get("name") or ""))
        n_fr = _norm(str(e.get("name_fr") or ""))
        return d_en, d_fr, n_en, n_fr

    def resolve(self, query: str) -> dict[str, Any] | None:
        """Resolve a user query (id, dex, EN/FR name, form, or fuzzy typo) to one entry."""
        raw = query.strip()
        if not raw:
            return None

        if raw in self._by_id:
            return self._by_id[raw]

        num_str = raw.lstrip("#")
        if num_str.isdigit():
            dex = int(num_str)
            if dex in self._base_by_dex:
                return self._base_by_dex[dex]
            for e in self.entries:
                if e["dex"] == dex:
                    return e
            return None

        q_norm = _norm(raw)
        if not q_norm:
            return None

        if q_norm in self._base_by_name:
            return self._base_by_name[q_norm]

        if q_norm in self._by_display_norm:
            return self._by_display_norm[q_norm]

        # Token set match against BOTH EN and FR display names
        q_tokens = q_norm.split()
        token_matches: list[tuple[int, dict[str, Any]]] = []
        for e in self.entries:
            d_en, d_fr, _n_en, _n_fr = self._entry_search_norms(e)
            for d_str in (d_en, d_fr):
                if not d_str:
                    continue
                e_tokens = d_str.split()
                if all(any(t == et or et.startswith(t) for et in e_tokens) for t in q_tokens):
                    score = 0
                    if e["is_shiny"] and "shiny" not in q_tokens:
                        score += 50
                    if e["is_female"] and "female" not in q_tokens:
                        score += 20
                    if not e["is_base"] and len(q_tokens) == 1:
                        score += 10
                    score += abs(len(e_tokens) - len(q_tokens))
                    token_matches.append((score, e))
                    break
        if token_matches:
            token_matches.sort(key=lambda item: (item[0], item[1]["dex"], item[1]["id"]))
            return token_matches[0][1]

        # Substring match on base species EN/FR, then display_name EN/FR
        for e in self.entries:
            if e["is_base"]:
                _, _, n_en, n_fr = self._entry_search_norms(e)
                if q_norm in n_en or (n_fr and q_norm in n_fr):
                    return e
        for e in self.entries:
            d_en, d_fr, _, _ = self._entry_search_norms(e)
            if q_norm in d_en or (d_fr and q_norm in d_fr):
                return e

        # Fuzzy match (#66) against base names (EN/FR) and full display names (EN/FR)
        best_ratio = 0.0
        best_entry: dict[str, Any] | None = None
        want_shiny = "shiny" in q_tokens
        for e in self.entries:
            if e["is_shiny"] and not want_shiny:
                continue
            d_en, d_fr, n_en, n_fr = self._entry_search_norms(e)
            candidates = [d_en, d_fr]
            if e["is_base"] and len(q_tokens) == 1:
                candidates.extend([n_en, n_fr])
            ratio = max(
                (difflib.SequenceMatcher(None, q_norm, c).ratio() for c in candidates if c),
                default=0.0,
            )
            # Slight bonus for base forms when query is a single word
            adj = ratio + (0.04 if e["is_base"] and len(q_tokens) == 1 else 0.0)
            if ratio >= 0.72 and adj > best_ratio:
                best_ratio = adj
                best_entry = e

        return best_entry

    def search(self, query: str, include_variants: bool = True, limit: int = 25) -> list[dict[str, Any]]:
        raw = query.strip()
        if not raw:
            return []

        def _anim_quality_rank(e: dict[str, Any]) -> int:
            if is_well_animated(e):
                return 0
            if entry_has_real_walk(e):
                return 1
            return 2

        num_str = raw.lstrip("#")
        if num_str.isdigit():
            dex = int(num_str)
            matches = [
                e for e in self.entries
                if e["dex"] == dex and (include_variants or e["is_base"])
            ]
            matches.sort(
                key=lambda e: (
                    _anim_quality_rank(e),
                    0 if e["is_base"] else (2 if e["is_shiny"] else 1),
                    e["id"],
                )
            )
            return matches[:limit]

        q_norm = _norm(raw)
        q_tokens = q_norm.split()
        scored: list[tuple[int, int, int, str, dict[str, Any]]] = []
        for e in self.entries:
            if not include_variants and not e["is_base"]:
                continue
            d_en, d_fr, n_en, n_fr = self._entry_search_norms(e)
            if e["is_base"] and q_norm in (n_en, n_fr):
                rank = 0
            elif q_norm in (d_en, d_fr):
                rank = 1
            elif e["is_base"] and (n_en.startswith(q_norm) or (n_fr and n_fr.startswith(q_norm))):
                rank = 2
            elif all(t in d_en for t in q_tokens) or (d_fr and all(t in d_fr for t in q_tokens)):
                rank = 3 if e["is_base"] else (5 if e["is_shiny"] else 4)
            else:
                continue
            q_rank = _anim_quality_rank(e)
            sort_group = (0, rank, q_rank) if rank <= 1 else (1, q_rank, rank)
            scored.append((sort_group[0] * 100 + sort_group[1] * 10 + sort_group[2], e["dex"], 0 if e["is_base"] else 1, e["id"], e))

        if scored:
            scored.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
            return [item[4] for item in scored[:limit]]

        # Fuzzy fallback (#66) when exact/substring search finds nothing
        fuzzy_scored: list[tuple[float, int, int, str, dict[str, Any]]] = []
        for e in self.entries:
            if not include_variants and not e["is_base"]:
                continue
            d_en, d_fr, n_en, n_fr = self._entry_search_norms(e)
            ratio = max(
                (difflib.SequenceMatcher(None, q_norm, c).ratio() for c in (d_en, d_fr, n_en, n_fr) if c),
                default=0.0,
            )
            if ratio >= 0.65:
                fuzzy_scored.append((-ratio, _anim_quality_rank(e), 0 if e["is_base"] else 1, e["id"], e))
        fuzzy_scored.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
        return [item[4] for item in fuzzy_scored[:limit]]

    def get_shiny_variant(
        self,
        entry: dict[str, Any],
        complete_only: bool = True,
    ) -> dict[str, Any] | None:
        if entry.get("is_shiny"):
            return entry

        require_real_walk = bool(complete_only and entry_has_real_walk(entry))
        cache_key = (entry["id"], require_real_walk)
        if cache_key in self._shiny_variant_cache:
            return self._shiny_variant_cache[cache_key]

        dkey = get_dedup_key(entry)
        candidates = self._shinies_by_key.get(dkey, [])
        if require_real_walk:
            filtered = [c for c in candidates if entry_has_real_walk(c)]
        else:
            filtered = list(candidates)
        if not filtered:
            self._shiny_variant_cache[cache_key] = None
            return None

        entry_tokens = set(_norm(str(entry.get("form") or "")).split())
        entry_altcolor = "altcolor" in entry_tokens
        entry_female = bool(entry.get("is_female"))
        expected_ids = {f"{entry['id']}/0001"}
        if entry.get("is_base"):
            expected_ids.add(f"{entry['dex_str']}/0000/0001")

        def _rank(cand: dict[str, Any]) -> tuple[int, int, int, int, int, int, str]:
            c_tokens = set(_norm(str(cand.get("form") or "")).split())
            c_altcolor = "altcolor" in c_tokens
            c_female = bool(cand.get("is_female"))
            return (
                0 if entry_has_real_walk(cand) else 1,
                0 if is_well_animated(cand) else 1,
                0 if cand["id"] in expected_ids else 1,
                0 if c_altcolor == entry_altcolor else 1,
                0 if c_female == entry_female else 1,
                len(str(cand.get("form") or "")),
                str(cand["id"]),
            )

        best = min(filtered, key=_rank)
        self._shiny_variant_cache[cache_key] = best
        return best

    def eligible_random_pool(
        self,
        complete_only: bool = True,
        base_only: bool = False,
        include_keys: set[tuple[int, str]] | None = None,
        exclude_keys: set[tuple[int, str]] | None = None,
        gens: set[int] | None = None,
        types: set[str] | None = None,
        megas_only: bool = False,
        starters_only: bool = False,
        legendaries_only: bool = False,
    ) -> list[dict[str, Any]]:
        """Return canonical non-shiny entries eligible for random selection."""
        canonical_map = self._canonical_complete if complete_only else self._canonical_all
        norm_types = {_norm(t) for t in (types or ())}
        out: list[dict[str, Any]] = []
        for dkey, e in canonical_map.items():
            if exclude_keys and dkey in exclude_keys:
                continue
            if include_keys is not None and dkey not in include_keys:
                continue
            if base_only and not e.get("is_base"):
                continue
            if complete_only and not entry_has_real_walk(e):
                continue
            if gens and int(e.get("generation", 0)) not in gens:
                continue
            if norm_types:
                entry_types = {_norm(t) for t in (e.get("types") or [])} | {
                    _norm(t) for t in (e.get("types_fr") or [])
                }
                if not (entry_types & norm_types):
                    continue
            if megas_only and "mega" not in _norm(str(e.get("form") or "")).split():
                continue
            if starters_only and not e.get("is_starter"):
                continue
            if legendaries_only and not (e.get("is_legendary") or e.get("is_mythical")):
                continue
            out.append(e)
        return out

    def pick_random(
        self,
        count: int = 1,
        complete_only: bool = True,
        base_only: bool = False,
        exclude_ids: set[str] | None = None,
        exclude_keys: set[tuple[int, str]] | None = None,
        include_keys: set[tuple[int, str]] | None = None,
        shiny_rate: float = DEFAULT_SHINY_RATE,
        gens: set[int] | None = None,
        types: set[str] | None = None,
        megas_only: bool = False,
        starters_only: bool = False,
        legendaries_only: bool = False,
        rarity_weights: bool = False,
    ) -> list[dict[str, Any]]:
        """Pick random distinct forms with real multi-frame Walk (unique dedup_key), applying shiny_rate."""
        if count <= 0:
            return []
        try:
            rate = float(shiny_rate)
        except (TypeError, ValueError):
            rate = DEFAULT_SHINY_RATE
        rate = max(0.0, min(1.0, rate))

        excluded: set[tuple[int, str]] = set(exclude_keys or ())
        if exclude_ids:
            for eid in exclude_ids:
                existing = self._by_id.get(eid)
                if existing is not None:
                    excluded.add(get_dedup_key(existing))

        pool = self.eligible_random_pool(
            complete_only=complete_only,
            base_only=base_only,
            include_keys=include_keys,
            exclude_keys=excluded,
            gens=gens,
            types=types,
            megas_only=megas_only,
            starters_only=starters_only,
            legendaries_only=legendaries_only,
        )
        if rate >= 1.0:
            shiny_capable = [
                e for e in pool if self.get_shiny_variant(e, complete_only=complete_only) is not None
            ]
            if shiny_capable:
                pool = shiny_capable

        if not pool and not complete_only:
            pool = [
                e
                for dkey, e in self._canonical_all.items()
                if dkey not in excluded and (include_keys is None or dkey in include_keys)
            ]

        if not pool:
            return []

        take = min(count, len(pool))
        if rarity_weights and take < len(pool):
            chosen = self._weighted_sample_without_replacement(pool, take)
        else:
            chosen = random.sample(pool, take)

        if rate <= 0.0:
            return chosen

        result: list[dict[str, Any]] = []
        for entry in chosen:
            if rate >= 1.0 or random.random() < rate:
                shiny = self.get_shiny_variant(entry, complete_only=complete_only)
                result.append(shiny if shiny is not None else entry)
            else:
                result.append(entry)
        return result

    @staticmethod
    def _weighted_sample_without_replacement(pool: list[dict[str, Any]], k: int) -> list[dict[str, Any]]:
        remaining = list(pool)
        weights: list[float] = []
        for e in remaining:
            if e.get("is_mythical"):
                w = 0.12
            elif e.get("is_legendary"):
                w = 0.20
            elif "mega" in _norm(str(e.get("form") or "")).split():
                w = 0.35
            else:
                w = 1.0
            weights.append(w)

        chosen: list[dict[str, Any]] = []
        for _ in range(min(k, len(remaining))):
            pick = random.choices(range(len(remaining)), weights=weights, k=1)[0]
            chosen.append(remaining.pop(pick))
            weights.pop(pick)
        return chosen
