-- Hookset flies catalog schema (PostgreSQL 16)
-- Taken as-is from the plan doc "Hookset flies database plan", rev 43.
-- Run first:  psql -d hookset -f sql/01_schema.sql

BEGIN;

-- =========================================================
-- Lookups: small vocabularies kept in one place
-- =========================================================

CREATE TABLE fly_type (
    id      SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name    VARCHAR(30)  NOT NULL UNIQUE,   -- Dry, Emerger, Wet, Nymph, Euro Nymph, Streamer, Topwater, Terrestrial ...
    slug    VARCHAR(30)  NOT NULL UNIQUE,
    image   VARCHAR(100) NOT NULL           -- moved here from every fly row
);

CREATE TABLE color (
    id      SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name    VARCHAR(40) NOT NULL UNIQUE,    -- Olive, Tan, Chartreuse, Ginger, Grizzly, Natural
    slug    VARCHAR(40) NOT NULL UNIQUE
);

CREATE TABLE component (
    id          SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        VARCHAR(30) NOT NULL UNIQUE,  -- Thread, Bead, Weight, Tail, Rib, Body, Wing, Hackle, Head
    sort_order  SMALLINT    NOT NULL UNIQUE   -- rough tying order, so recipes print in order
);

CREATE TABLE hook_size (
    id          SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    label       VARCHAR(5) NOT NULL UNIQUE,   -- '32' down to '1', then '1/0', '2/0'
    sort_order  SMALLINT   NOT NULL UNIQUE    -- higher number means a bigger hook
);

CREATE TABLE material_category (
    id      SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name    VARCHAR(40) NOT NULL UNIQUE     -- Thread, Hair, Feather, Fur, Dubbing, Wire, Bead, Foam, Flash
);

CREATE TABLE hook_brand (
    id      SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name    VARCHAR(60) NOT NULL UNIQUE     -- Tiemco, Daiichi, Dai-Riki, Mustad, Firehole, Hanak
);

CREATE TABLE hook_style (
    id      SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name    VARCHAR(40) NOT NULL UNIQUE     -- Dry, Nymph, Curved, Streamer, Jig, Saltwater
);

CREATE TABLE source (
    id           SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name         VARCHAR(100) NOT NULL UNIQUE,
    license      VARCHAR(100) NOT NULL,     -- 'Hand entered', 'CC BY-SA 4.0', 'Used with permission'
    attribution  VARCHAR(300) NULL          -- the credit line the API must show
);

-- =========================================================
-- Patterns and variants
-- =========================================================

CREATE TABLE pattern (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fly_type_id   SMALLINT     NOT NULL REFERENCES fly_type (id),
    base_pattern_id BIGINT     NULL REFERENCES pattern (id),   -- Parachute Adams points to Adams
    water         VARCHAR(5)   NOT NULL DEFAULT 'Fresh' CHECK (water IN ('Fresh', 'Salt', 'Both')),
    typical_size_small_id SMALLINT NULL REFERENCES hook_size (id),   -- typical range, e.g. 20 to 10 from Wikipedia;
    typical_size_large_id SMALLINT NULL REFERENCES hook_size (id),   -- shown when a variant lists few sizes
    name          VARCHAR(150) NOT NULL,
    slug          VARCHAR(160) NOT NULL UNIQUE,   -- set once, never rebuilt on rename
    originator    VARCHAR(150) NULL,
    year_created  SMALLINT     NULL CHECK (year_created BETWEEN 1500 AND 2100),
    description   TEXT         NULL,
    source_id     SMALLINT     NOT NULL REFERENCES source (id),
    source_ref    VARCHAR(300) NULL,              -- page or record it came from
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- "Elk Hair Caddis" and "elk hair caddis" can't both exist
CREATE UNIQUE INDEX pattern_name_unique ON pattern (lower(name));

CREATE TABLE pattern_alias (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pattern_id  BIGINT       NOT NULL REFERENCES pattern (id) ON DELETE CASCADE,
    name        VARCHAR(150) NOT NULL              -- 'Deer Hair Caddis'
);

CREATE UNIQUE INDEX pattern_alias_name_unique ON pattern_alias (lower(name));

-- What a pattern imitates. Cuts across fly types: caddis has dries, emergers and nymphs.
CREATE TABLE imitation (
    id      SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name    VARCHAR(40) NOT NULL UNIQUE,    -- Caddis, Mayfly, Stonefly, Midge, Baitfish, Leech, Terrestrial, Attractor
    slug    VARCHAR(40) NOT NULL UNIQUE
);

-- Tag links keep the page that gave them, so two sources can tag one pattern and a
-- rerun of one page only replaces that page's tags. Read them with DISTINCT.
CREATE TABLE pattern_imitation (
    pattern_id      BIGINT       NOT NULL REFERENCES pattern (id) ON DELETE CASCADE,
    imitation_id    SMALLINT     NOT NULL REFERENCES imitation (id),
    -- the page that gave this tag: a rerun of that page replaces its own tags only
    source_id       SMALLINT     NOT NULL REFERENCES source (id),
    source_ref      VARCHAR(300) NOT NULL DEFAULT '',

    PRIMARY KEY (pattern_id, imitation_id, source_id, source_ref)   -- Woolly Bugger: Leech and Baitfish
);

-- The fish a pattern is for. Like imitation, it cuts across fly types: bass get
-- poppers and streamers. Freshwater vs saltwater stays on pattern.water.
CREATE TABLE target_fish (
    id      SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name    VARCHAR(40) NOT NULL UNIQUE,    -- Trout, Bass, Panfish, Pike, Carp, Tarpon
    slug    VARCHAR(40) NOT NULL UNIQUE
);

CREATE TABLE pattern_target_fish (
    pattern_id      BIGINT       NOT NULL REFERENCES pattern (id) ON DELETE CASCADE,
    target_fish_id  SMALLINT     NOT NULL REFERENCES target_fish (id),
    -- the page that gave this tag: a rerun of that page replaces its own tags only
    source_id       SMALLINT     NOT NULL REFERENCES source (id),
    source_ref      VARCHAR(300) NOT NULL DEFAULT '',

    PRIMARY KEY (pattern_id, target_fish_id, source_id, source_ref)  -- Clouser Minnow: Bass, Striped Bass, Redfish
);

-- Other fly types a page also names. pattern.fly_type_id stays the one main type;
-- a page tagged dry and terrestrial is Terrestrial with Dry here. Optional.
CREATE TABLE pattern_fly_type (
    pattern_id      BIGINT       NOT NULL REFERENCES pattern (id) ON DELETE CASCADE,
    fly_type_id     SMALLINT     NOT NULL REFERENCES fly_type (id),
    -- the page that gave this tag: a rerun of that page replaces its own tags only
    source_id       SMALLINT     NOT NULL REFERENCES source (id),
    source_ref      VARCHAR(300) NOT NULL DEFAULT '',

    PRIMARY KEY (pattern_id, fly_type_id, source_id, source_ref)
);

-- How a fly is built, when that isn't its type: Foam, Tube, Spey, Intruder.
CREATE TABLE style_tag (
    id      SMALLINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name    VARCHAR(40) NOT NULL UNIQUE,
    slug    VARCHAR(40) NOT NULL UNIQUE
);

CREATE TABLE pattern_style_tag (
    pattern_id      BIGINT       NOT NULL REFERENCES pattern (id) ON DELETE CASCADE,
    style_tag_id    SMALLINT     NOT NULL REFERENCES style_tag (id),
    -- the page that gave this tag: a rerun of that page replaces its own tags only
    source_id       SMALLINT     NOT NULL REFERENCES source (id),
    source_ref      VARCHAR(300) NOT NULL DEFAULT '',

    PRIMARY KEY (pattern_id, style_tag_id, source_id, source_ref)
);

CREATE TABLE variant (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pattern_id   BIGINT       NOT NULL REFERENCES pattern (id),
    name         VARCHAR(100) NOT NULL,          -- 'Original', 'Olive', 'Royal', 'Beadhead'
    slug         VARCHAR(110) NOT NULL,
    is_original  BOOLEAN      NOT NULL DEFAULT false,
    retired_at   TIMESTAMPTZ  NULL,               -- set instead of deleting, so catches never break
    notes        TEXT         NULL,
    tutorial_url VARCHAR(500) NULL,               -- how-to-tie video or page; steps are not copied
    source_id    SMALLINT     NOT NULL REFERENCES source (id),
    source_ref   VARCHAR(300) NULL,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),

    UNIQUE (pattern_id, slug)
);

CREATE UNIQUE INDEX variant_name_unique ON variant (pattern_id, lower(name));

-- at most one original per pattern
CREATE UNIQUE INDEX variant_one_original ON variant (pattern_id) WHERE is_original;

CREATE TABLE variant_color (
    variant_id  BIGINT   NOT NULL REFERENCES variant (id) ON DELETE CASCADE,
    color_id    SMALLINT NOT NULL REFERENCES color (id),
    position    SMALLINT NOT NULL CHECK (position >= 1),   -- 1 = main color

    PRIMARY KEY (variant_id, position),
    UNIQUE (variant_id, color_id)
);

CREATE TABLE variant_size (
    variant_id    BIGINT   NOT NULL REFERENCES variant (id) ON DELETE CASCADE,
    hook_size_id  SMALLINT NOT NULL REFERENCES hook_size (id),

    PRIMARY KEY (variant_id, hook_size_id)
);

-- =========================================================
-- Hooks
-- =========================================================

CREATE TABLE hook (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    hook_brand_id  SMALLINT    NOT NULL REFERENCES hook_brand (id),
    model          VARCHAR(40) NOT NULL,           -- '100', '2487', '1100'
    slug           VARCHAR(80) NOT NULL UNIQUE,    -- 'tiemco-2487'
    hook_style_id  SMALLINT    NOT NULL REFERENCES hook_style (id),
    shank_x        SMALLINT    NOT NULL DEFAULT 0 CHECK (shank_x BETWEEN -4 AND 9),  -- 2 = 2X long, -2 = 2X short
    wire_x         SMALLINT    NOT NULL DEFAULT 0 CHECK (wire_x BETWEEN -4 AND 4),   -- -1 = 1X fine, 2 = 2X heavy
    gap_x          SMALLINT    NOT NULL DEFAULT 0 CHECK (gap_x BETWEEN 0 AND 4),     -- 2 = 2X wide
    eye            VARCHAR(10) NOT NULL CHECK (eye IN ('Down', 'Straight', 'Up')),
    barb           VARCHAR(10) NOT NULL CHECK (barb IN ('Barbed', 'Barbless', 'Both')),
    bend           VARCHAR(30) NULL,               -- Round, Sproat, Curved; left open for now
    finish         VARCHAR(40) NULL,               -- Bronze, Black Nickel
    source_id      SMALLINT    NOT NULL REFERENCES source (id),
    source_ref     VARCHAR(300) NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),

    UNIQUE (hook_brand_id, model)
);

CREATE TABLE hook_size_offered (
    hook_id       BIGINT   NOT NULL REFERENCES hook (id) ON DELETE CASCADE,
    hook_size_id  SMALLINT NOT NULL REFERENCES hook_size (id),

    PRIMARY KEY (hook_id, hook_size_id)
);

CREATE TABLE variant_hook (
    variant_id  BIGINT  NOT NULL REFERENCES variant (id) ON DELETE CASCADE,
    hook_id     BIGINT  NOT NULL REFERENCES hook (id),
    is_primary  BOOLEAN NOT NULL DEFAULT false,

    PRIMARY KEY (variant_id, hook_id)
);

-- at most one main hook per variant
CREATE UNIQUE INDEX variant_hook_one_primary ON variant_hook (variant_id) WHERE is_primary;

-- =========================================================
-- Materials and recipes
-- =========================================================

CREATE TABLE material (
    id                    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    material_category_id  SMALLINT     NOT NULL REFERENCES material_category (id),
    name                  VARCHAR(100) NOT NULL,   -- 'Elk hair', 'Rooster dry fly hackle', 'Copper wire'
    slug                  VARCHAR(110) NOT NULL UNIQUE,
    is_synthetic          BOOLEAN      NOT NULL DEFAULT false   -- foam, Antron, flash; a fly's natural vs synthetic is derived from its recipe
);

CREATE UNIQUE INDEX material_name_unique ON material (lower(name));

CREATE TABLE recipe_line (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    variant_id    BIGINT       NOT NULL REFERENCES variant (id) ON DELETE CASCADE,
    component_id  SMALLINT     NOT NULL REFERENCES component (id),
    position      SMALLINT     NOT NULL DEFAULT 1 CHECK (position >= 1),  -- 2 = second material in the same part
    material_id   BIGINT       NOT NULL REFERENCES material (id),
    color_id      SMALLINT     NULL REFERENCES color (id),
    spec          VARCHAR(40)  NULL,     -- '8/0', '70 denier', 'Fine', '7/64 in'
    notes         VARCHAR(200) NULL,     -- 'palmered', 'butts clipped short'

    UNIQUE (variant_id, component_id, position)
);

COMMIT;
