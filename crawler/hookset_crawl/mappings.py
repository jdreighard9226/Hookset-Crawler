"""Load the vocabularies (from the database) and the mapping CSVs (from mappings/).

The database lookups are the list of allowed values. The mapping CSVs say how
messy source text turns into one of those values. Both are edited by hand;
the crawler only reads them.
"""
from __future__ import annotations

import csv
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


def _key(text: str) -> str:
    return " ".join(text.lower().replace("’", "'").split())


@dataclass
class Vocab:
    """Allowed values, read from the lookup tables."""
    fly_types: set[str]
    colors: dict[str, str]            # lowercased name -> name
    components: dict[str, str]
    imitations: dict[str, str]
    hook_sizes: set[str]
    hook_brands: dict[str, str]
    material_categories: set[str]
    hooks: set[tuple[str, str]]       # (brand, model) rows already in the hook table
    sources: set[str]
    target_fish: dict[str, str] = field(default_factory=dict)
    style_tags: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_db(cls, psql: list[str]) -> "Vocab":
        def col(sql: str) -> list[str]:
            out = subprocess.run(psql + ["-tAc", sql], check=True, capture_output=True, text=True).stdout
            return [line for line in out.splitlines() if line]

        hooks = {tuple(r.split("|", 1)) for r in
                 col("SELECT b.name || '|' || h.model FROM hook h JOIN hook_brand b ON b.id = h.hook_brand_id")}
        return cls(
            fly_types=set(col("SELECT name FROM fly_type")),
            colors={_key(n): n for n in col("SELECT name FROM color")},
            components={_key(n): n for n in col("SELECT name FROM component")},
            imitations={_key(n): n for n in col("SELECT name FROM imitation")},
            hook_sizes=set(col("SELECT label FROM hook_size")),
            hook_brands={_key(n): n for n in col("SELECT name FROM hook_brand")},
            material_categories=set(col("SELECT name FROM material_category")),
            hooks=hooks,
            sources=set(col("SELECT name FROM source")),
            target_fish={_key(n): n for n in col("SELECT name FROM target_fish")},
            style_tags={_key(n): n for n in col("SELECT name FROM style_tag")},
        )


@dataclass
class Material:
    name: str
    category: str
    is_synthetic: bool
    component: str | None = None   # the part it always goes on, whatever the label says


@dataclass
class Mappings:
    colors: dict[str, str] = field(default_factory=dict)        # raw -> color name
    materials: dict[str, Material] = field(default_factory=dict)  # raw -> Material
    components: dict[str, str] = field(default_factory=dict)    # raw label -> component name
    tags: dict[str, tuple[str, str]] = field(default_factory=dict)  # raw tag -> (kind, value)
    tag_type_if_none: dict[str, str] = field(default_factory=dict)  # raw tag -> fly type when nothing else names one
    hook_brands: dict[str, str] = field(default_factory=dict)   # 'tmc' -> 'Tiemco'
    modifiers: set[str] = field(default_factory=set)            # words that make a variant: beadhead, flashback
    styles: set[str] = field(default_factory=set)               # words that make a new pattern: parachute
    wikipedia_fields: dict[str, str] = field(default_factory=dict)  # infobox key -> target
    pattern_names: dict[str, str] = field(default_factory=dict)     # raw name -> pattern name
    pattern_types: dict[str, str] = field(default_factory=dict)     # pattern name -> fly type, when it has one
    placeholders: dict[str, str] = field(default_factory=dict)      # 'none' -> 'skip', 'match body' -> 'note'
    descriptors: set[str] = field(default_factory=set)              # 'soft', 'rough'
    type_words: dict[str, str] = field(default_factory=dict)        # 'scud' -> 'Nymph'
    hook_words: set[str] = field(default_factory=set)               # 'aberdeen', 'size'
    target_fish: dict[str, str] = field(default_factory=dict)       # 'bluegill' -> 'Panfish'
    type_over: dict[str, list[str]] = field(default_factory=dict)   # 'Dry' -> ['Terrestrial']
    casual_phrases: set[str] = field(default_factory=set)           # 'another', 'fly tying'
    casual_generic: set[str] = field(default_factory=set)           # 'fly', 'small', 'panfish'
    casual_ok: set[str] = field(default_factory=set)                # titles to load anyway

    @classmethod
    def load(cls, folder: Path) -> "Mappings":
        m = cls()
        for row in _rows(folder / "colors.csv"):
            m.colors[_key(row["raw"])] = row["color"]
        for row in _rows(folder / "materials.csv"):
            m.materials[_key(row["raw"])] = Material(row["material"], row["category"],
                                                     row["is_synthetic"].strip().lower() == "true",
                                                     (row.get("component") or "").strip() or None)
        for row in _rows(folder / "components.csv"):
            m.components[_key(row["raw"])] = row["component"]
        for row in _rows(folder / "tags.csv"):
            m.tags[_key(row["raw"])] = (row["kind"], row["value"])
            if (row.get("type_if_none") or "").strip():
                m.tag_type_if_none[_key(row["raw"])] = row["type_if_none"].strip()
        for row in _rows(folder / "hook_brands.csv"):
            m.hook_brands[_key(row["raw"])] = row["brand"]
        m.modifiers = {_key(r["word"]) for r in _rows(folder / "modifiers.csv")}
        m.styles = {_key(r["word"]) for r in _rows(folder / "styles.csv")}
        for row in _rows(folder / "wikipedia_fields.csv"):
            m.wikipedia_fields[_key(row["field"])] = row["target"]
        for row in _rows(folder / "pattern_names.csv"):
            m.pattern_names[_key(row["raw"])] = row["pattern"]
            if (row.get("fly_type") or "").strip():
                m.pattern_types[row["pattern"]] = row["fly_type"].strip()
        for row in _optional(folder / "placeholders.csv"):
            m.placeholders[_key(row["raw"])] = row["action"].strip()
        m.descriptors = {_key(r["word"]) for r in _optional(folder / "descriptors.csv")}
        for row in _optional(folder / "type_words.csv"):
            m.type_words[_key(row["word"])] = row["fly_type"].strip()
        m.hook_words = {_key(r["word"]) for r in _optional(folder / "hook_words.csv")}
        for row in _optional(folder / "target_fish.csv"):
            m.target_fish[_key(row["raw"])] = row["target_fish"].strip()
        for row in _optional(folder / "type_priority.csv"):
            m.type_over.setdefault(row["less_specific"].strip(), []).append(row["more_specific"].strip())
        for row in _optional(folder / "casual_words.csv"):
            (m.casual_phrases if row["kind"].strip() == "phrase" else m.casual_generic).add(_key(row["word"]))
        m.casual_ok = {_key(r["title"]) for r in _optional(folder / "casual_ok.csv")}
        return m


def _rows(path: Path):
    with path.open(newline="", encoding="utf-8") as f:
        yield from (r for r in csv.DictReader(f) if not r[next(iter(r))].startswith("#"))


def _optional(path: Path):
    """A mapping file added later: a missing file just means no lines yet."""
    return _rows(path) if path.exists() else iter(())


key = _key
