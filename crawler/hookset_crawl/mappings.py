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
        )


@dataclass
class Material:
    name: str
    category: str
    is_synthetic: bool


@dataclass
class Mappings:
    colors: dict[str, str] = field(default_factory=dict)        # raw -> color name
    materials: dict[str, Material] = field(default_factory=dict)  # raw -> Material
    components: dict[str, str] = field(default_factory=dict)    # raw label -> component name
    tags: dict[str, tuple[str, str]] = field(default_factory=dict)  # raw tag -> (kind, value)
    hook_brands: dict[str, str] = field(default_factory=dict)   # 'tmc' -> 'Tiemco'
    modifiers: set[str] = field(default_factory=set)            # words that make a variant: beadhead, flashback
    styles: set[str] = field(default_factory=set)               # words that make a new pattern: parachute
    wikipedia_fields: dict[str, str] = field(default_factory=dict)  # infobox key -> target
    pattern_names: dict[str, str] = field(default_factory=dict)     # raw name -> pattern name

    @classmethod
    def load(cls, folder: Path) -> "Mappings":
        m = cls()
        for row in _rows(folder / "colors.csv"):
            m.colors[_key(row["raw"])] = row["color"]
        for row in _rows(folder / "materials.csv"):
            m.materials[_key(row["raw"])] = Material(row["material"], row["category"],
                                                     row["is_synthetic"].strip().lower() == "true")
        for row in _rows(folder / "components.csv"):
            m.components[_key(row["raw"])] = row["component"]
        for row in _rows(folder / "tags.csv"):
            m.tags[_key(row["raw"])] = (row["kind"], row["value"])
        for row in _rows(folder / "hook_brands.csv"):
            m.hook_brands[_key(row["raw"])] = row["brand"]
        m.modifiers = {_key(r["word"]) for r in _rows(folder / "modifiers.csv")}
        m.styles = {_key(r["word"]) for r in _rows(folder / "styles.csv")}
        for row in _rows(folder / "wikipedia_fields.csv"):
            m.wikipedia_fields[_key(row["field"])] = row["target"]
        for row in _rows(folder / "pattern_names.csv"):
            m.pattern_names[_key(row["raw"])] = row["pattern"]
        return m


def _rows(path: Path):
    with path.open(newline="", encoding="utf-8") as f:
        yield from (r for r in csv.DictReader(f) if not r[next(iter(r))].startswith("#"))


key = _key
