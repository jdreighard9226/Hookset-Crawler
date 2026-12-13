"""Run one source through the pipeline: fetch -> parse -> normalize -> review -> load.

Examples (from the crawler/ folder):
    python -m hookset_crawl faol      --limit 300 --psql "psql -d hookset"
    python -m hookset_crawl wikipedia --limit 300 --psql "psql -d hookset"
    python -m hookset_crawl v1 --seed-file ../Hookset-V1/sql/scripts/hookset_flies_with_slugs.sql --psql "psql -d hookset"

Leave out --psql to write load_<source>.sql without running it. Every run writes,
under --out (default ./out):
    raw/<source>/...          cached pages (fetch once, parse many times)
    fetch_log.csv             every request: fetched, cache, refused, rate_limited
    parsed_<source>.jsonl     what the adapter got out of each page, before mapping
    review_<source>.csv       everything that didn't map: fix a mapping file and rerun
    problems_<source>.csv     pages that failed to parse
    duplicates_<source>.csv   records that landed on a pattern + variant already seen this run
    load_<source>.sql         the statements that were (or would be) run
"""
from __future__ import annotations

import argparse
import csv
import shlex
import sys
from collections import Counter
from pathlib import Path

from .adapters import faol, v1_seed, wikipedia
from .fetch import Fetcher, HostBlocked
from .load import write_and_load
from .mappings import Mappings, Vocab
from .normalize import Normalizer

HERE = Path(__file__).resolve().parent.parent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="hookset_crawl")
    ap.add_argument("source", choices=["faol", "wikipedia", "v1"])
    ap.add_argument("--limit", type=int, default=300, help="most patterns to fetch")
    ap.add_argument("--psql", required=True,
                    help='psql command for your database, e.g. "psql -d hookset". The lookups are read from it.')
    ap.add_argument("--no-load", action="store_true", help="write load_<source>.sql but don't run it")
    ap.add_argument("--out", type=Path, default=HERE / "out")
    ap.add_argument("--mappings", type=Path, default=HERE / "mappings")
    ap.add_argument("--delay", type=float, default=3.0, help="seconds between requests to one host")
    ap.add_argument("--seed-file", type=Path, help="V1 seed SQL file (v1 source only)")
    ap.add_argument("--wiki-template", default="Template:Infobox fly")
    args = ap.parse_args(argv)

    psql = shlex.split(args.psql)
    vocab = Vocab.from_db(psql)
    maps = Mappings.load(args.mappings)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)

    problems: list[dict] = []
    raws = []
    stopped = None
    fetcher = Fetcher(out / "raw", out / "fetch_log.csv", delay_seconds=args.delay)
    try:
        if args.source == "faol":
            gen = faol.crawl(fetcher, args.limit, problems)
        elif args.source == "wikipedia":
            gen = wikipedia.crawl(fetcher, args.limit, problems, maps.wikipedia_fields, args.wiki_template)
        else:
            if not args.seed_file:
                ap.error("v1 needs --seed-file")
            gen = v1_seed.crawl(args.seed_file, problems)
        for raw in gen:
            raws.append(raw)
    except (HostBlocked, PermissionError) as exc:
        stopped = str(exc)
        print(f"STOPPED: {exc}", file=sys.stderr)
    except Exception as exc:
        stopped = f"{type(exc).__name__}: {exc}"
        print(f"STOPPED: {stopped}", file=sys.stderr)
    finally:
        fetcher.close()

    name = args.source
    with (out / f"parsed_{name}.jsonl").open("w", encoding="utf-8") as f:
        for r in raws:
            f.write(r.model_dump_json() + "\n")

    norm = Normalizer(vocab, maps)
    clean, seen, dups = [], {}, []
    for raw in raws:
        c = norm.clean(raw)
        if c is None:
            continue
        k = (c.pattern_slug, c.variant_slug)
        if k in seen:
            dups.append({"pattern": c.pattern_name, "variant": c.variant_name,
                         "first": seen[k], "again": c.source_ref})
        else:
            seen[k] = c.source_ref
        clean.append(c)

    # One review row per distinct problem, with how many records hit it and the first page it came from.
    grouped: dict[tuple, dict] = {}
    for r in norm.review:
        k = (r.field, r.raw_value.lower(), r.reason)
        if k not in grouped:
            grouped[k] = {"field": r.field, "raw_value": r.raw_value, "reason": r.reason,
                          "count": 0, "first_seen": r.source_ref}
        grouped[k]["count"] += 1
    review_rows = sorted(grouped.values(), key=lambda g: (g["field"], -g["count"], g["raw_value"]))
    _write_csv(out / f"review_{name}.csv", review_rows, ["field", "raw_value", "reason", "count", "first_seen"])
    _write_csv(out / f"problems_{name}.csv", problems, ["source", "url", "error"])
    _write_csv(out / f"duplicates_{name}.csv", dups, ["pattern", "variant", "first", "again"])
    write_and_load(clean, out / f"load_{name}.sql", None if args.no_load else psql)

    by_field = Counter(r.field for r in norm.review)
    print(f"\n{name}: {len(raws)} parsed, {len(problems)} parse failures, {len(clean)} clean records, "
          f"{len({(c.pattern_slug) for c in clean})} patterns, {len(seen)} variants, {len(dups)} duplicates")
    print("review: distinct problems by field:", dict(Counter(g["field"] for g in review_rows)) or "none",
          "| records affected by field:", dict(by_field) or "none")
    held = sum(1 for r in norm.review if r.field == "casual")
    if held:
        print(f"held back {held} casual posts: see field 'casual' in review_{name}.csv")
    if stopped:
        print("crawl stopped early:", stopped)
    return 0


def _write_csv(path: Path, rows: list[dict], header: list[str]):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    sys.exit(main())
