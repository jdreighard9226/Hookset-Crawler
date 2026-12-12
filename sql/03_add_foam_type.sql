-- Adds the Foam fly type to a database built before it was in 02_lookups.sql.
-- Safe to run more than once. A fresh database gets it from 02_lookups.sql.
--   psql -d hookset -f sql/03_add_foam_type.sql
INSERT INTO fly_type (name, slug, image) VALUES ('Foam', 'foam', 'foam.png')
ON CONFLICT (name) DO NOTHING;
