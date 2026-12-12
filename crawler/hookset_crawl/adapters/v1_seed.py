"""Hookset-V1 seed adapter: reads sql/scripts/hookset_flies_with_slugs.sql from the V1 repo.

Each row is (userId, type, name, color, minSize, maxSize, image, slug), under a
'-- Source: <url>' comment naming the retailer page it came from.

Per the plan, V1's size ranges go on the pattern's typical size range, not on
the variant, because V1 only stored a min and max.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterator

from ..models import RawRecipe

SOURCE = "Hookset V1 seed"
ROW = re.compile(r"\(NULL,\s*'([^']*)',\s*'((?:[^']|'')*)',\s*'((?:[^']|'')*)',\s*(\d+),\s*(\d+),")


def crawl(seed_file: Path, problems: list[dict]) -> Iterator[RawRecipe]:
    current_url = str(seed_file)
    for n, line in enumerate(seed_file.read_text(encoding="utf-8").splitlines(), start=1):
        src = re.match(r"\s*-- Source:\s*(\S+)", line)
        if src:
            current_url = src.group(1)
            continue
        m = ROW.search(line)
        if not m:
            if line.strip().startswith("(NULL"):
                problems.append({"source": SOURCE, "url": f"line {n}", "error": "row didn't parse"})
            continue
        fly_type, name, color, min_size, max_size = m.groups()
        yield RawRecipe(
            source=SOURCE,
            source_ref=current_url,
            title=name.replace("''", "'"),
            fly_type=[fly_type],
            colors=[color.replace("''", "'")],
            typical_sizes=[f"{min_size}-{max_size}"],
        )
