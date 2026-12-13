-- Brings a database built from main's 01_schema.sql and 02_lookups.sql up to date
-- with the Dec 12-13, 2026 changes. Safe to run more than once. A fresh database
-- built from this branch's 01 and 02 already has all of it.
--   psql -U postgres -d hookset -f sql/03_upgrade_existing_db.sql
BEGIN;

-- New fly types. Foam is a style tag now, not a type: drop it if an earlier copy of
-- this file added it and nothing uses it yet.
INSERT INTO fly_type (name, slug, image) VALUES
    ('Euro Nymph',  'euro-nymph',  'euro-nymph.png'),
    ('Terrestrial', 'terrestrial', 'terrestrial.png')
ON CONFLICT (name) DO NOTHING;
DELETE FROM fly_type f WHERE f.name = 'Foam'
    AND NOT EXISTS (SELECT 1 FROM pattern p WHERE p.fly_type_id = f.id);

INSERT INTO imitation (name, slug) VALUES
    ('Shrimp', 'shrimp'), ('Crab', 'crab'), ('Sowbug', 'sowbug'),
    ('Frog', 'frog'), ('Mouse', 'mouse'), ('Flesh', 'flesh')
ON CONFLICT (name) DO NOTHING;

-- pattern_imitation keeps the page that gave each tag, so a rerun of a page can
-- replace its own tags. Existing rows get the pattern's own source.
ALTER TABLE pattern_imitation ADD COLUMN IF NOT EXISTS source_id  SMALLINT REFERENCES source (id);
ALTER TABLE pattern_imitation ADD COLUMN IF NOT EXISTS source_ref VARCHAR(300) NOT NULL DEFAULT '';
UPDATE pattern_imitation pi SET source_id = p.source_id, source_ref = COALESCE(p.source_ref, '')
    FROM pattern p WHERE p.id = pi.pattern_id AND pi.source_id IS NULL;
ALTER TABLE pattern_imitation ALTER COLUMN source_id SET NOT NULL;
ALTER TABLE pattern_imitation DROP CONSTRAINT IF EXISTS pattern_imitation_pkey;
ALTER TABLE pattern_imitation ADD PRIMARY KEY (pattern_id, imitation_id, source_id, source_ref);

-- Target fish
CREATE TABLE IF NOT EXISTS target_fish (
    id      SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name    VARCHAR(40) NOT NULL UNIQUE,
    slug    VARCHAR(40) NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS pattern_target_fish (
    pattern_id      BIGINT       NOT NULL REFERENCES pattern (id) ON DELETE CASCADE,
    target_fish_id  SMALLINT     NOT NULL REFERENCES target_fish (id),
    source_id       SMALLINT     NOT NULL REFERENCES source (id),
    source_ref      VARCHAR(300) NOT NULL DEFAULT '',
    PRIMARY KEY (pattern_id, target_fish_id, source_id, source_ref)
);
INSERT INTO target_fish (name, slug) VALUES
    ('Trout',        'trout'),
    ('Grayling',     'grayling'),
    ('Whitefish',    'whitefish'),
    ('Steelhead',    'steelhead'),
    ('Salmon',       'salmon'),
    ('Bass',         'bass'),
    ('Panfish',      'panfish'),
    ('Pike',         'pike'),
    ('Musky',        'musky'),
    ('Carp',         'carp'),
    ('Striped Bass', 'striped-bass'),
    ('Bonefish',     'bonefish'),
    ('Tarpon',       'tarpon'),
    ('Permit',       'permit'),
    ('Redfish',      'redfish'),
    ('Snook',        'snook'),
    ('Bluefish',     'bluefish')
ON CONFLICT (name) DO NOTHING;

-- Second fly types
CREATE TABLE IF NOT EXISTS pattern_fly_type (
    pattern_id      BIGINT       NOT NULL REFERENCES pattern (id) ON DELETE CASCADE,
    fly_type_id     SMALLINT     NOT NULL REFERENCES fly_type (id),
    source_id       SMALLINT     NOT NULL REFERENCES source (id),
    source_ref      VARCHAR(300) NOT NULL DEFAULT '',
    PRIMARY KEY (pattern_id, fly_type_id, source_id, source_ref)
);

-- Style tags
CREATE TABLE IF NOT EXISTS style_tag (
    id      SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name    VARCHAR(40) NOT NULL UNIQUE,
    slug    VARCHAR(40) NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS pattern_style_tag (
    pattern_id      BIGINT       NOT NULL REFERENCES pattern (id) ON DELETE CASCADE,
    style_tag_id    SMALLINT     NOT NULL REFERENCES style_tag (id),
    source_id       SMALLINT     NOT NULL REFERENCES source (id),
    source_ref      VARCHAR(300) NOT NULL DEFAULT '',
    PRIMARY KEY (pattern_id, style_tag_id, source_id, source_ref)
);
INSERT INTO style_tag (name, slug) VALUES
    ('Foam', 'foam'), ('Tube', 'tube'), ('Spey', 'spey'), ('Intruder', 'intruder')
ON CONFLICT (name) DO NOTHING;

COMMIT;
