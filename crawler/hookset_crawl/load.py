"""Write clean recipes as one SQL file, then run it with psql in one transaction.

Why a SQL file instead of a driver: you can open load_<source>.sql and read
exactly what will hit the database before it does. (The plan names psycopg for
the real importer; the statements would be the same.)

Match rules, from the plan:
- pattern by slug          (the page that created it sets type and water)
- variant by pattern + slug
- sizes merge across sources (ON CONFLICT DO NOTHING)
- colors, hooks and recipe lines: the first source to give them wins;
  a later source never overwrites them

Reruns (Dec 13): a rerun of a page replaces what that page gave, so a fix in the
mappings shows up in the database instead of piling on top of the old values.
- pattern type and water: updated when the page is the one that created the pattern
- tags (imitations, target fish, other types, style tags): each link row keeps the
  page that gave it; the page's old rows are deleted, then its new ones inserted.
  Other pages' tags on the same pattern stay.
- colors, hooks and recipe lines: replaced when the page is the one that created
  the variant. A later source still never overwrites them.
- sizes and aliases still only add (no page is stored on them).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from .models import CleanRecipe
from .text import slugify


def lit(value) -> str:
    """Python value -> SQL literal."""
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def pattern_id(slug: str) -> str:
    return f"(SELECT id FROM pattern WHERE slug = {lit(slug)})"


def variant_id(p_slug: str, v_slug: str) -> str:
    return (f"(SELECT v.id FROM variant v JOIN pattern p ON p.id = v.pattern_id "
            f"WHERE p.slug = {lit(p_slug)} AND v.slug = {lit(v_slug)})")


def size_id(label: str | None) -> str:
    return "NULL" if label is None else f"(SELECT id FROM hook_size WHERE label = {lit(label)})"


# (table, id column, lookup table, CleanRecipe field)
TAG_LINKS = [
    ("pattern_imitation", "imitation_id", "imitation", "imitations"),
    ("pattern_target_fish", "target_fish_id", "target_fish", "target_fish"),
    ("pattern_fly_type", "fly_type_id", "fly_type", "other_types"),
    ("pattern_style_tag", "style_tag_id", "style_tag", "style_tags"),
]


def recipe_sql(r: CleanRecipe, clear_page: bool = True, clear_variant: bool = True) -> str:
    """clear_page / clear_variant: delete what this page gave before, the first time
    this batch writes the page (or the page's variant). write_and_load sets them, so
    two records from one page don't wipe each other."""
    src = f"(SELECT id FROM source WHERE name = {lit(r.source)})"
    ref = lit(r.source_ref or "")
    vid = variant_id(r.pattern_slug, r.variant_slug)
    owner = f"pattern.source_id = EXCLUDED.source_id AND pattern.source_ref IS NOT DISTINCT FROM EXCLUDED.source_ref"
    out = [f"-- {r.pattern_name} / {r.variant_name}   <- {r.source_ref}"]

    out.append(
        "INSERT INTO pattern (fly_type_id, water, typical_size_small_id, typical_size_large_id, name, slug, "
        "originator, year_created, source_id, source_ref)\n"
        f"VALUES ((SELECT id FROM fly_type WHERE name = {lit(r.fly_type)}), {lit(r.water)}, "
        f"{size_id(r.typical_small)}, {size_id(r.typical_large)}, {lit(r.pattern_name)}, {lit(r.pattern_slug)}, "
        f"{lit(r.originator)}, {lit(r.year)}, {src}, {lit(r.source_ref)})\n"
        "ON CONFLICT (slug) DO UPDATE SET\n"
        "    -- a rerun of the page that created the pattern can change its type and water\n"
        f"    fly_type_id  = CASE WHEN {owner} THEN EXCLUDED.fly_type_id ELSE pattern.fly_type_id END,\n"
        f"    water        = CASE WHEN {owner} THEN EXCLUDED.water ELSE pattern.water END,\n"
        "    originator   = COALESCE(pattern.originator, EXCLUDED.originator),\n"
        "    year_created = COALESCE(pattern.year_created, EXCLUDED.year_created),\n"
        "    -- widen the typical range when another source states a wider one\n"
        "    typical_size_small_id = (SELECT id FROM hook_size WHERE id IN (pattern.typical_size_small_id, "
        "EXCLUDED.typical_size_small_id) ORDER BY sort_order ASC LIMIT 1),\n"
        "    typical_size_large_id = (SELECT id FROM hook_size WHERE id IN (pattern.typical_size_large_id, "
        "EXCLUDED.typical_size_large_id) ORDER BY sort_order DESC LIMIT 1),\n"
        "    updated_at   = now();"
    )
    for alias in r.aliases:
        out.append(f"INSERT INTO pattern_alias (pattern_id, name) VALUES ({pattern_id(r.pattern_slug)}, {lit(alias)}) "
                   "ON CONFLICT DO NOTHING;")
    for table, col, lookup, attr in TAG_LINKS:
        if clear_page:
            out.append(f"DELETE FROM {table} WHERE source_id = {src} AND source_ref = {ref};")
        for name in getattr(r, attr):
            out.append(f"INSERT INTO {table} (pattern_id, {col}, source_id, source_ref) "
                       f"VALUES ({pattern_id(r.pattern_slug)}, (SELECT id FROM {lookup} WHERE name = {lit(name)}), "
                       f"{src}, {ref}) ON CONFLICT DO NOTHING;")

    is_original = r.variant_name == "Original"
    out.append(
        "INSERT INTO variant (pattern_id, name, slug, is_original, tutorial_url, source_id, source_ref)\n"
        f"VALUES ({pattern_id(r.pattern_slug)}, {lit(r.variant_name)}, {lit(r.variant_slug)}, {lit(is_original)}, "
        f"{lit(r.tutorial_url)}, {src}, {lit(r.source_ref)})\n"
        "ON CONFLICT (pattern_id, slug) DO UPDATE SET\n"
        "    tutorial_url = COALESCE(variant.tutorial_url, EXCLUDED.tutorial_url),\n"
        "    updated_at   = now();"
    )
    if clear_variant:
        # this page created the variant: its colors, hooks and lines are replaced below
        mine = (f"EXISTS (SELECT 1 FROM variant WHERE id = {vid} AND source_id = {src} "
                f"AND source_ref IS NOT DISTINCT FROM {lit(r.source_ref)})")
        for table in ("variant_color", "variant_hook", "recipe_line"):
            out.append(f"DELETE FROM {table} WHERE variant_id = {vid} AND {mine};")
    if r.colors:
        values = ", ".join(f"({i}, {lit(c)})" for i, c in enumerate(r.colors, start=1))
        out.append(
            "INSERT INTO variant_color (variant_id, color_id, position)\n"
            f"SELECT {vid}, c.id, x.pos FROM (VALUES {values}) AS x(pos, name) JOIN color c ON c.name = x.name\n"
            f"WHERE NOT EXISTS (SELECT 1 FROM variant_color WHERE variant_id = {vid});"
        )
    for label in r.sizes:
        out.append(f"INSERT INTO variant_size (variant_id, hook_size_id) VALUES ({vid}, {size_id(label)}) "
                   "ON CONFLICT DO NOTHING;")
    if r.hooks:
        rows = ", ".join(f"({lit(i == 0)}, {lit(b)}, {lit(m)})" for i, (b, m) in enumerate(r.hooks))
        out.append(
            "INSERT INTO variant_hook (variant_id, hook_id, is_primary)\n"
            f"SELECT {vid}, h.id, x.prim FROM (VALUES {rows}) AS x(prim, brand, model)\n"
            "JOIN hook_brand b ON b.name = x.brand JOIN hook h ON h.hook_brand_id = b.id AND h.model = x.model\n"
            f"WHERE NOT EXISTS (SELECT 1 FROM variant_hook WHERE variant_id = {vid});"
        )
    if r.lines:
        for line in r.lines:
            out.append(
                "INSERT INTO material (material_category_id, name, slug, is_synthetic) "
                f"VALUES ((SELECT id FROM material_category WHERE name = {lit(line.material_category)}), "
                f"{lit(line.material)}, {lit(slugify(line.material))}, {lit(line.material_is_synthetic)}) "
                "ON CONFLICT DO NOTHING;"
            )
        rows = ",\n    ".join(
            f"({lit(l.component)}, {l.position}, {lit(slugify(l.material))}, {lit(l.color)}, {lit(l.spec)}, {lit(l.notes)})"
            for l in r.lines)
        out.append(
            "INSERT INTO recipe_line (variant_id, component_id, position, material_id, color_id, spec, notes)\n"
            f"SELECT {vid}, comp.id, x.pos, m.id, col.id, x.spec, x.notes FROM (VALUES\n    {rows}\n"
            ") AS x(component, pos, material_slug, color, spec, notes)\n"
            "JOIN component comp ON comp.name = x.component\n"
            "JOIN material m ON m.slug = x.material_slug\n"
            "LEFT JOIN color col ON col.name = x.color\n"
            f"WHERE NOT EXISTS (SELECT 1 FROM recipe_line WHERE variant_id = {vid});"
        )
    return "\n".join(out) + "\n"


def write_and_load(recipes: list[CleanRecipe], sql_path: Path, psql: list[str] | None) -> None:
    sql_path.parent.mkdir(parents=True, exist_ok=True)
    with sql_path.open("w", encoding="utf-8") as f:
        f.write("-- Generated by hookset_crawl. One transaction for the whole source.\nBEGIN;\n\n")
        pages, variants = set(), set()
        for r in recipes:
            page = (r.source, r.source_ref)
            variant = page + (r.pattern_slug, r.variant_slug)
            f.write(recipe_sql(r, page not in pages, variant not in variants) + "\n")
            pages.add(page)
            variants.add(variant)
        f.write("COMMIT;\n")
    if psql:
        subprocess.run(psql + ["-v", "ON_ERROR_STOP=1", "-q", "-f", str(sql_path)], check=True)
