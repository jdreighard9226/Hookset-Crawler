"""The in-between records every adapter produces.

An adapter's only job is to turn one source's pages into RawRecipe objects.
Nothing here is cleaned up yet: every field holds the text the way the source
wrote it. normalize.py turns a RawRecipe into a CleanRecipe that matches the
database, and logs anything it can't map to the review CSV.
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class RawLine(BaseModel):
    """One line of a recipe, as written: 'Hackle: Ginger rooster, palmered'."""
    part: str                      # 'Hackle'
    text: str                      # 'Ginger rooster, palmered'


class RawRecipe(BaseModel):
    source: str                    # must match source.name in the database
    source_ref: str                # the page this came from
    title: str                     # the fly's name as the source wrote it
    fly_type: list[str] = Field(default_factory=list)    # tags or labels that hint at a type
    water: list[str] = Field(default_factory=list)
    imitates: list[str] = Field(default_factory=list)
    target_fish: list[str] = Field(default_factory=list)  # 'Target species: trout, bluegill'
    originator: str | None = None
    year: str | None = None
    aliases: list[str] = Field(default_factory=list)
    colors: list[str] = Field(default_factory=list)     # main colors, if the source states them
    sizes: list[str] = Field(default_factory=list)      # size text, as written: '12-16', '#14'
    typical_sizes: list[str] = Field(default_factory=list)  # a pattern-level range (Wikipedia, V1)
    hooks: list[str] = Field(default_factory=list)      # 'TMC 2487', 'Tiemco 100 or equivalent'
    lines: list[RawLine] = Field(default_factory=list)
    tutorial_url: str | None = None


class CleanLine(BaseModel):
    component: str                 # component.name
    position: int
    material: str                  # material.name (from mappings/materials.csv)
    material_category: str
    material_is_synthetic: bool
    color: str | None = None       # color.name
    spec: str | None = None        # '8/0', 'fine'
    notes: str | None = None       # 'palmered'


class CleanRecipe(BaseModel):
    source: str
    source_ref: str
    pattern_name: str
    pattern_slug: str
    variant_name: str
    variant_slug: str
    fly_type: str                  # fly_type.name: the one main type
    other_types: list[str] = Field(default_factory=list)    # other fly types the page names
    water: str = "Fresh"
    imitations: list[str] = Field(default_factory=list)
    target_fish: list[str] = Field(default_factory=list)    # target_fish.name
    style_tags: list[str] = Field(default_factory=list)     # style_tag.name: Foam, Tube
    originator: str | None = None
    year: int | None = None
    aliases: list[str] = Field(default_factory=list)
    colors: list[str] = Field(default_factory=list)
    sizes: list[str] = Field(default_factory=list)          # hook_size.label
    typical_small: str | None = None                        # hook_size.label of the smallest hook
    typical_large: str | None = None                        # hook_size.label of the biggest hook
    hooks: list[tuple[str, str]] = Field(default_factory=list)  # (brand, model), first is primary
    lines: list[CleanLine] = Field(default_factory=list)
    tutorial_url: str | None = None


class ReviewRow(BaseModel):
    """Something the crawler couldn't decide. You fix a mapping file or a lookup and rerun."""
    source: str
    source_ref: str
    field: str                     # 'color', 'material', 'hook', 'component', 'fly_type', 'size', 'parse'
    raw_value: str
    reason: str
