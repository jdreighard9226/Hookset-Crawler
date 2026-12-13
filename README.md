# Hookset-Crawler

Schema, lookups and the crawler that seeds the Hookset flies database (PostgreSQL).

Built from the plan doc "Hookset flies database plan" (rev 43).

## What's here

| Path | What it is |
|---|---|
| `sql/01_schema.sql` | The plan's DDL, unchanged |
| `sql/02_lookups.sql` | Hand-seeded lookups: 10 fly types (the plan's 8 plus Euro Nymph and Terrestrial), 18 parts, 37 hook sizes, 15 material categories, 8 hook styles, 20 imitations, 17 target fish, 4 style tags (Foam, Tube, Spey, Intruder), 16 hook brands, 4 sources, 80 colors |
| `sql/03_upgrade_existing_db.sql` | Brings a database built from main's 01 and 02 up to date: new fly types and imitations, the target fish, second type and style tag tables, and page columns on the imitation links. Safe to rerun. A fresh database doesn't need it |
| `sql/90_coverage.sql` | The plan's coverage checks, plus a list of likely base patterns |
| `crawler/` | The Python pipeline (see below) |

Generated output is not in the repo. Every run writes it to `crawler/out/`, which is git-ignored.

## Set up the database

```
createdb hookset
psql -d hookset -f sql/01_schema.sql
psql -d hookset -f sql/02_lookups.sql
```

A database built before Dec 13, 2026 (from main) needs `sql/03_upgrade_existing_db.sql` once.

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
                    modifiers, styles, known pattern names, Wikipedia infobox fields,
                    placeholders ('none', 'match body'), descriptors ('soft'),
                    type words ('scud', 'emerger'), hook filler words ('aberdeen'),
                    fish names (target_fish.csv), which type beats which
                    (type_priority.csv) and the casual post check (casual_words.csv,
                    casual_ok.csv)
  tests/            offline parser tests; test_faol_first_run.py uses lines from the
                    first real FAOL run (tests/fixtures/faol_first_run.jsonl)
```

Each run writes to `crawler/out/`: the page cache (`raw/`), `fetch_log.csv`, `parsed_<source>.jsonl`,
`review_<source>.csv`, `problems_<source>.csv`, `duplicates_<source>.csv` and `load_<source>.sql`.

The loop is: run, read `out/review_<source>.csv`, add lines to a mapping CSV or a lookup row, rerun.
Nothing is fetched twice.

## Rules the loader follows

- Pattern matched by slug; the page that created it sets type and water; typical size range widens across sources.
- Variant matched by pattern + slug. A title with no color or modifier becomes "Original".
- Sizes merge across sources. Colors, hooks and recipe lines: the first source wins.
- A rerun of a page replaces what that page gave: its tags (each tag link keeps its page),
  and the type, water, colors, hooks and recipe lines of the pattern and variant it created.
  Other pages' tags and values stay. Sizes and aliases still only add.
- One main type per pattern (`pattern.fly_type_id`). Other types a page's tags name go in
  `pattern_fly_type`. Imitations, target fish and style tags are link tables too.
- A casual forum post ('Fly Tying with Black Bear Fur', 'Another small one') isn't loaded:
  it's listed in the review CSV with field `casual`. `casual_words.csv` decides what counts;
  add a title to `casual_ok.csv` to load it anyway.
- A recipe with no mappable fly type is skipped (fly_type_id is NOT NULL). A recipe line with
  an unmapped material is skipped (material_id is NOT NULL). Both are logged.
- Leading words in `styles.csv` (Parachute, Comparadun ...) start a new pattern, per the plan.
- A title's color only becomes the variant when the source states the color (V1) or the
  rest of the title is in `pattern_names.csv`. Otherwise the title stays whole
  ('Tan Alpaca'), with a review row so you can add the base name.
- With no type tag, the type comes from (in order) `pattern_names.csv`, a type word in
  the title, a type word on the Hook line, a tag's `type_if_none` (terrestrial -> Terrestrial,
  mouse -> Topwater, crayfish and flesh -> Streamer), then Topwater for a foam fly. Word and
  foam matches get a review row.
- `type_priority.csv`: Terrestrial beats Dry, so a page tagged both is Terrestrial, with Dry
  kept as a second type.
- Foam is a style tag, from a 'foam' tag, the word in the title, or a foam material.
- Target fish come from fish tags and the 'Target species' line (`target_fish.csv`).
- A Thread line is always thread; text that isn't a known color goes to its notes.
  A material with a `component` in `materials.csv` goes on that part whatever the label
  says (FAOL's form has no Legs or Rib line, so 'rubber legs' is under Hackle).

## Not verified yet

- FAOL was first run for real on 20 topics (Dec 12, 2026); `tests/test_faol_first_run.py`
  covers what that run showed. Two topics had no 'Label: value' lines and still fail.
- The Wikipedia parser has only seen made-up pages in `tests/`. Expect its first real run
  to need changes in `wikipedia_fields.csv` and possibly the template name (`--wiki-template`).
- The hook table is empty (hook crawl isn't built), so every recipe hook goes to review.
