-- Adds the fly types and imitations added on Dec 12, 2026 to a database built
-- before they were in 02_lookups.sql. Safe to run more than once.
-- A fresh database gets them from 02_lookups.sql.
--   psql -d hookset -f sql/03_add_fly_types.sql
BEGIN;
INSERT INTO fly_type (name, slug, image) VALUES
    ('Foam',        'foam',        'foam.png'),
    ('Euro Nymph',  'euro-nymph',  'euro-nymph.png'),
    ('Terrestrial', 'terrestrial', 'terrestrial.png')
ON CONFLICT (name) DO NOTHING;
INSERT INTO imitation (name, slug) VALUES
    ('Shrimp', 'shrimp'), ('Crab', 'crab'), ('Sowbug', 'sowbug'),
    ('Frog', 'frog'), ('Mouse', 'mouse'), ('Flesh', 'flesh')
ON CONFLICT (name) DO NOTHING;
COMMIT;
