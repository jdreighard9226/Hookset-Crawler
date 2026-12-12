# Hookset-Crawler

Schema, lookups and the crawler that seeds the Hookset flies database (PostgreSQL).

Built from the plan doc "Hookset flies database plan" (rev 43).

## What's here

| Path | What it is |
|---|---|
| `sql/01_schema.sql` | The plan's DDL, unchanged |
| `sql/02_lookups.sql` | Hand-seeded lookups: 8 fly types, 18 parts, 37 hook sizes, 15 material categories, 8 hook styles, 14 imitations, 16 hook brands, 4 sources, 80 colors |
| `sql/90_coverage.sql` | The plan's coverage checks, plus a list of likely base patterns |
| `crawler/` | The Python pipeline (see below) |

Generated output is not in the repo. Every run writes it to `crawler/out/`, which is git-ignored.

## Set up the database

```
createdb hookset
psql -d hookset -f sql/01_schema.sql
psql -d hookset -f sql/02_lookups.sql
```

Then load data with the crawler (below), and check coverage:

```
psql -d hookset -f sql/90_coverage.sql
```

## Run the crawler

From the `crawler/` folder:

```
pip install -r requirements.txt
python -m unittest tests.test_offline -v     # parser checks, no network

# V1 import, from a local clone of Hookset-V1
python -m hookset_crawl v1 --seed-file ../../Hookset-V1/sql/scripts/hookset_flies_with_slugs.sql --psql "psql -d hookset"

# Real crawl
export HOOKSET_CONTACT="you@example.com"     # goes in the user agent
python -m hookset_crawl faol      --limit 300 --psql "psql -d hookset"
python -m hookset_crawl wikipedia --limit 300 --psql "psql -d hookset"
```

Add `--no-load` to write `out/load_<source>.sql` without running it. At 3 seconds a request,
300 FAOL patterns is about 300 topic pages plus about 10 listing pages, so roughly 16 minutes
the first time. Reruns read the cache in `out/raw/` and take seconds.

### Windows (PowerShell)

Put the PostgreSQL `bin` folder on PATH for this session, so `psql` and `createdb` work and
`--psql` doesn't need a full path. Change `17` to your installed version.

```
$env:Path += ";C:\Program Files\PostgreSQL\17\bin"
$env:HOOKSET_CONTACT = "you@example.com"
```

If you connect as the `postgres` user, add `-U postgres` to every `createdb` and `psql` command,
including inside `--psql`:

```
createdb -U postgres hookset
psql -U postgres -d hookset -f sql\01_schema.sql
psql -U postgres -d hookset -f sql\02_lookups.sql
cd crawler
python -m hookset_crawl faol --limit 300 --psql "psql -U postgres -d hookset"
```

Set `$env:PGPASSWORD` for the session, or use a `pgpass.conf` file, so psql doesn't stop to
ask for the password on every call. Don't commit either.

## How the crawler is laid out

```
crawler/
  hookset_crawl/
    fetch.py        cache, robots.txt, 3 s per host, Retry-After on 429, stops a host after 3 refusals
    adapters/       one file per source; each turns pages into RawRecipe and nothing else
      faol.py         Discourse JSON: /c/fly-patterns/5.json?page=N, then /t/<slug>/<id>.json
      wikipedia.py    embeddedin the fly infobox template, wikitext 50 pages per request
      v1_seed.py      reads V1's seed SQL
    models.py       RawRecipe (as written) and CleanRecipe (matches the tables)
    text.py         slugs, 'Label: value' lines, size ranges, splitting 'Tan 8/0, palmered'
    mappings.py     reads the lookups from the database and the CSVs in mappings/
    normalize.py    RawRecipe -> CleanRecipe; never invents a value, logs to review instead
    load.py         writes load_<source>.sql (one transaction) and runs it with psql
  mappings/         hand-edited CSVs: colors, materials, parts, tags, hook brands,
                    modifiers, styles, known pattern names, Wikipedia infobox fields
  tests/            offline parser tests
```

Each run writes to `crawler/out/`: the page cache (`raw/`), `fetch_log.csv`, `parsed_<source>.jsonl`,
`review_<source>.csv`, `problems_<source>.csv`, `duplicates_<source>.csv` and `load_<source>.sql`.

The loop is: run, read `out/review_<source>.csv`, add lines to a mapping CSV or a lookup row, rerun.
Nothing is fetched twice.

## Rules the loader follows

- Pattern matched by slug; the first source sets type and water; typical size range widens across sources.
- Variant matched by pattern + slug. A title with no color or modifier becomes "Original".
- Sizes merge across sources. Colors, hooks and recipe lines: the first source wins.
- A recipe with no mappable fly type is skipped (fly_type_id is NOT NULL). A recipe line with
  an unmapped material is skipped (material_id is NOT NULL). Both are logged.
- Leading words in `styles.csv` (Parachute, Comparadun ...) start a new pattern, per the plan.

## Not verified yet

- FAOL and Wikipedia parsers were written against Discourse's standard JSON and a generic
  infobox, then tested only on made-up pages in `tests/`. Expect the first real run to need
  changes in `components.csv`, `tags.csv`, `wikipedia_fields.csv` and possibly the template
  name (`--wiki-template`).
- The hook table is empty (hook crawl isn't built), so every recipe hook goes to review.
