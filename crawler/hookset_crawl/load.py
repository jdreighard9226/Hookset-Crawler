"""Write clean recipes as one SQL file, then run it with psql in one transaction.

Why a SQL file instead of a driver: you can open load_<source>.sql and read
exactly what will hit the database before it does. (The plan names psycopg for
the real importer; the statements would be the same.)

Match rules, from the plan:
- pattern by slug          (first source to create it sets type and water)
- variant by pattern + slug
- sizes merge across sources (ON CONFLICT DO NOTHING)
- colors, hooks and recipe lines: the first source to give them wins;
  a later source never overwrites them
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


def recipe_sql(r: CleanRecipe) -> str:
    src = f"(SELECT id FROM source WHERE name = {lit(r.source)})"
    vid = variant_id(r.pattern_slug, r.variant_slug)
    out = [f"-- {r.pattern_name} / {r.variant_name}   <- {r.source_ref}"]

    out.append(
        "INSERT INTO pattern (fly_type_id, water, typical_size_small_id, typical_size_large_id, name, slug, "
        "originator, year_created, source_id, source_ref)\n"
        f"VALUES ((SELECT id FROM fly_type WHERE name = {lit(r.fly_type)}), {lit(r.water)}, "
        f"{size_id(r.typical_small)}, {size_id(r.typical_large)}, {lit(r.pattern_name)}, {lit(r.pattern_slug)}, "
        f"{lit(r.originator)}, {lit(r.year)}, {src}, {lit(r.source_ref)})\n"
        "ON CONFLICT (slug) DO UPDATE SET\n"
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
    for imitation in r.imitations:
        out.append(f"INSERT INTO pattern_imitation (pattern_id, imitation_id) VALUES ({pattern_id(r.pattern_slug)}, "
                   f"(SELECT id FROM imitation WHERE name = {lit(imitation)})) ON CONFLICT DO NOTHING;")

    is_original = r.variant_name == "Original"
    out.append(
        "INSERT INTO variant (pattern_id, name, slug, is_original, tutorial_url, source_id, source_ref)\n"
        f"VALUES ({pattern_id(r.pattern_slug)}, {lit(r.variant_name)}, {lit(r.variant_slug)}, {lit(is_original)}, "
        f"{lit(r.tutorial_url)}, {src}, {lit(r.source_ref)})\n"
        "ON CONFLICT (pattern_id, slug) DO UPDATE SET\n"
        "    tutorial_url = COALESCE(variant.tutorial_url, EXCLUDED.tutorial_url),\n"
        "    updated_at   = now();"
    )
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
        for r in recipes:
            f.write(recipe_sql(r) + "\n")
        f.write("COMMIT;\n")
    if psql:
        subprocess.run(psql + ["-v", "ON_ERROR_STOP=1", "-q", "-f", str(sql_path)], check=True)
