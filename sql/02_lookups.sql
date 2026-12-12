-- Hand-seeded lookups for the Hookset flies catalog.
-- Run after 01_schema.sql:  psql -d hookset -f sql/02_lookups.sql
--
-- These are the small vocabularies you control. The crawler never adds a row
-- to any of these tables. A value it can't map goes to the review CSV instead,
-- and you decide whether it becomes a new row here or a new line in a mapping file.

BEGIN;

-- ---------------------------------------------------------
-- Fly types: the 8 from the plan's Decisions, plus Foam, Euro Nymph and Terrestrial
-- (Dec 12: JD asked for every main type). One type per pattern, by how the fly is
-- fished. What it imitates goes in imitation tags, and salt vs fresh in pattern.water.
-- Foam is named for its material, so the crawler only uses it when nothing on the
-- page names another type.
-- ---------------------------------------------------------
INSERT INTO fly_type (name, slug, image) VALUES
    ('Dry',                 'dry',                 'dry.png'),
    ('Emerger',             'emerger',             'emerger.png'),
    ('Wet',                 'wet',                 'wet.png'),
    ('Nymph',               'nymph',               'nymph.png'),
    ('Streamer',            'streamer',            'streamer.png'),
    ('Topwater',            'topwater',            'topwater.png'),
    ('Egg & Worm',          'egg-worm',            'egg-worm.png'),
    ('Salmon & Steelhead',  'salmon-steelhead',    'salmon-steelhead.png'),
    ('Foam',                'foam',                'foam.png'),
    ('Euro Nymph',          'euro-nymph',          'euro-nymph.png'),
    ('Terrestrial',         'terrestrial',         'terrestrial.png');

-- ---------------------------------------------------------
-- Fly parts, in rough tying order. The plan listed 11; I added Tag, Butt,
-- Eyes, Wing case, Collar, Antennae and Overbody because recipes use them
-- and every recipe line has to land on a part.
-- ---------------------------------------------------------
INSERT INTO component (name, sort_order) VALUES
    ('Thread',    10),
    ('Bead',      20),
    ('Weight',    30),
    ('Eyes',      40),
    ('Tag',       50),
    ('Tail',      60),
    ('Butt',      70),
    ('Rib',       80),
    ('Body',      90),
    ('Overbody', 100),
    ('Wing case',110),
    ('Thorax',   120),
    ('Legs',     130),
    ('Wing',     140),
    ('Hackle',   150),
    ('Collar',   160),
    ('Antennae', 170),
    ('Head',     180);

-- ---------------------------------------------------------
-- Hook sizes: 32 down to 1, then 1/0 to 5/0. 37 rows.
-- sort_order: size N (1 to 32) gets 33 - N, then 1/0 = 33 ... 5/0 = 37,
-- so ORDER BY sort_order goes smallest hook to biggest.
-- ---------------------------------------------------------
INSERT INTO hook_size (label, sort_order)
SELECT n::text, 33 - n FROM generate_series(32, 1, -1) AS n;

INSERT INTO hook_size (label, sort_order)
SELECT n || '/0', 32 + n FROM generate_series(1, 5) AS n;

-- ---------------------------------------------------------
-- Material categories
-- ---------------------------------------------------------
INSERT INTO material_category (name) VALUES
    ('Thread'), ('Wire'), ('Tinsel'), ('Bead'), ('Hair'), ('Feather'),
    ('Fur'), ('Dubbing'), ('Foam'), ('Flash'), ('Legs'), ('Eyes'),
    ('Chenille & Yarn'), ('Synthetic fiber'), ('Other');

-- ---------------------------------------------------------
-- Hook styles
-- ---------------------------------------------------------
INSERT INTO hook_style (name) VALUES
    ('Dry'), ('Wet'), ('Nymph'), ('Curved'), ('Streamer'), ('Jig'), ('Saltwater'), ('Shank');

-- ---------------------------------------------------------
-- What a fly imitates
-- ---------------------------------------------------------
INSERT INTO imitation (name, slug) VALUES
    ('Caddis',      'caddis'),
    ('Mayfly',      'mayfly'),
    ('Stonefly',    'stonefly'),
    ('Midge',       'midge'),
    ('Damselfly',   'damselfly'),
    ('Dragonfly',   'dragonfly'),
    ('Scud',        'scud'),
    ('Leech',       'leech'),
    ('Baitfish',    'baitfish'),
    ('Crayfish',    'crayfish'),
    ('Terrestrial', 'terrestrial'),
    ('Egg',         'egg'),
    ('Worm',        'worm'),
    ('Attractor',   'attractor'),
    ('Shrimp',      'shrimp'),
    ('Crab',        'crab'),
    ('Sowbug',      'sowbug'),
    ('Frog',        'frog'),
    ('Mouse',       'mouse'),
    ('Flesh',       'flesh');

-- ---------------------------------------------------------
-- Hook brands: the 16 makers in Woolly Bug's hook database
-- ---------------------------------------------------------
INSERT INTO hook_brand (name) VALUES
    ('Ahrex'), ('Partridge'), ('Daiichi'), ('Fulling Mill'), ('Tiemco'), ('Gamakatsu'),
    ('Mustad'), ('Hanak'), ('Demmon'), ('Sprite'), ('Firehole'), ('Kamasan'),
    ('Dai-Riki'), ('Fasna'), ('Fario'), ('Hends');

-- ---------------------------------------------------------
-- Sources. The crawler looks these up by name.
-- ---------------------------------------------------------
INSERT INTO source (name, license, attribution) VALUES
    ('Hookset curated',
     'Hand entered', NULL),
    ('Hookset V1 seed',
     'Facts from retailer product pages', 'Pattern, color and size facts gathered from fly shop product pages'),
    ('Fly Anglers Online',
     'Facts only from member posts', 'Recipe facts from Fly Anglers Online member posts'),
    ('Wikipedia',
     'CC BY-SA 4.0', 'From Wikipedia, licensed under CC BY-SA 4.0');

-- ---------------------------------------------------------
-- Colors. Base colors plus tier names that work as colors.
-- Grow this from the review CSV, never from the crawler directly.
-- ---------------------------------------------------------
INSERT INTO color (name, slug) VALUES
    ('Black','black'), ('White','white'), ('Gray','gray'), ('Dark Gray','dark-gray'), ('Light Gray','light-gray'),
    ('Dun','dun'), ('Blue Dun','blue-dun'), ('Medium Dun','medium-dun'), ('Light Dun','light-dun'), ('Dark Dun','dark-dun'),
    ('Brown','brown'), ('Dark Brown','dark-brown'), ('Light Brown','light-brown'), ('Tan','tan'), ('Light Tan','light-tan'),
    ('Cream','cream'), ('Ginger','ginger'), ('Light Ginger','light-ginger'), ('Furnace','furnace'), ('Coachman Brown','coachman-brown'),
    ('Badger','badger'), ('Grizzly','grizzly'), ('Cree','cree'), ('Natural','natural'), ('Rust','rust'),
    ('Cinnamon','cinnamon'), ('Mahogany','mahogany'), ('Sulphur','sulphur'), ('Yellow','yellow'),
    ('Pale Yellow','pale-yellow'), ('Golden','golden'), ('Gold','gold'), ('Silver','silver'), ('Copper','copper'),
    ('Red','red'), ('Wine','wine'), ('Claret','claret'), ('Maroon','maroon'), ('Burgundy','burgundy'),
    ('Pink','pink'), ('Hot Pink','hot-pink'), ('Salmon','salmon'), ('Peach','peach'), ('Orange','orange'),
    ('Fl. Orange','fl-orange'), ('Chartreuse','chartreuse'), ('Fl. Chartreuse','fl-chartreuse'), ('Green','green'), ('Light Green','light-green'),
    ('Dark Green','dark-green'), ('Olive','olive'), ('Light Olive','light-olive'), ('Dark Olive','dark-olive'), ('Brown Olive','brown-olive'),
    ('Olive Brown','olive-brown'), ('Insect Green','insect-green'), ('Kelly Green','kelly-green'), ('Blue','blue'), ('Light Blue','light-blue'),
    ('Dark Blue','dark-blue'), ('Royal Blue','royal-blue'), ('Purple','purple'), ('Violet','violet'), ('Lavender','lavender'),
    ('Peacock','peacock'), ('Pearl','pearl'), ('Holographic','holographic'), ('Rainbow','rainbow'), ('Fl. Yellow','fl-yellow'),
    ('Fl. Pink','fl-pink'), ('Fl. Green','fl-green'), ('Fl. Red','fl-red'), ('Clear','clear'), ('Amber','amber'),
    ('Smoke','smoke'), ('Bronze','bronze'), ('Gunmetal','gunmetal'), ('Black Nickel','black-nickel'), ('Sand','sand'),
    ('Khaki','khaki');

COMMIT;
