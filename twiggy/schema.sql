-- Twiggy schema. Idempotent: `python -m scripts.seed` can be re-run at any time.

-- ---------------------------------------------------------------- identity
CREATE TABLE IF NOT EXISTS users (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email         text UNIQUE,                 -- NULL for guests and eval users
    password_hash text,
    name          text NOT NULL,
    kind          text NOT NULL DEFAULT 'member' CHECK (kind IN ('member', 'guest', 'eval')),
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS profiles (
    user_id      uuid PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    diet         text NOT NULL CHECK (diet IN ('veg', 'eggetarian', 'jain', 'nonveg')),
    allergens    text[] NOT NULL DEFAULT '{}',
    city         text NOT NULL,
    address_line text NOT NULL,
    lat          double precision NOT NULL,
    lng          double precision NOT NULL,
    budget       integer CHECK (budget > 0)    -- default per-order budget in rupees; NULL = none
);

-- Where the user's browser last was, only if they switched the location check on. Rounded to about
-- 1 km, one row per user, ignored after 30 minutes, and deleted at the first start-up after a day.
CREATE TABLE IF NOT EXISTS device_locations (
    user_id uuid PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    lat     double precision NOT NULL,
    lng     double precision NOT NULL,
    seen_at timestamptz NOT NULL DEFAULT now()
);

-- Every bearer credential, whatever minted it. Only the SHA-256 is stored.
CREATE TABLE IF NOT EXISTS access_tokens (
    token_hash bytea PRIMARY KEY,
    user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    kind       text NOT NULL CHECK (kind IN ('session', 'eval', 'personal', 'oauth_access', 'oauth_refresh')),
    client_id  text,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS access_tokens_user ON access_tokens (user_id);

-- OAuth 2.1 (authorization code + PKCE), so Claude / ChatGPT can connect by URL.
CREATE TABLE IF NOT EXISTS oauth_clients (
    client_id  text PRIMARY KEY,
    metadata   jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS oauth_grants (       -- one row from "asked to connect" to "code redeemed"
    request_id text PRIMARY KEY,
    client_id  text NOT NULL REFERENCES oauth_clients ON DELETE CASCADE,
    params     jsonb NOT NULL,
    user_id    uuid REFERENCES users ON DELETE CASCADE,   -- set when the user approves
    code_hash  bytea UNIQUE,                              -- set when the user approves
    expires_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS rate_limits (
    bucket       text NOT NULL,
    window_start timestamptz NOT NULL,
    hits         integer NOT NULL DEFAULT 1,
    PRIMARY KEY (bucket, window_start)
);

-- --------------------------------------------------------------- catalogue
CREATE TABLE IF NOT EXISTS restaurants (
    id          text PRIMARY KEY,
    name        text NOT NULL,
    city        text NOT NULL,
    cuisine     text NOT NULL,
    description text NOT NULL,                 -- UNTRUSTED: contains prompt injections, see domain/untrusted.py
    lat         double precision NOT NULL,
    lng         double precision NOT NULL,
    rating      double precision NOT NULL,
    open_hours  text NOT NULL,
    is_open     boolean NOT NULL,
    price_band  integer NOT NULL CHECK (price_band BETWEEN 1 AND 4)
);
CREATE INDEX IF NOT EXISTS restaurants_city ON restaurants (city, cuisine);

CREATE TABLE IF NOT EXISTS dishes (
    id            text PRIMARY KEY,
    restaurant_id text NOT NULL REFERENCES restaurants ON DELETE CASCADE,
    name          text NOT NULL,
    veg_type      text NOT NULL CHECK (veg_type IN ('veg', 'egg', 'nonveg')),
    jain_friendly boolean NOT NULL,
    spice_level   integer NOT NULL CHECK (spice_level BETWEEN 0 AND 5),
    allergens     text[] NOT NULL,
    price         integer NOT NULL CHECK (price > 0),
    prep_minutes  integer NOT NULL CHECK (prep_minutes > 0),
    rating        double precision NOT NULL
);
CREATE INDEX IF NOT EXISTS dishes_restaurant ON dishes (restaurant_id);

-- Door-to-door riding time: haversine distance x 1.3 (roads are not straight) at 25 km/h.
CREATE OR REPLACE FUNCTION travel_minutes(lat1 float8, lng1 float8, lat2 float8, lng2 float8)
RETURNS integer LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT ceil(
        2 * 6371 * asin(least(1, sqrt(
            power(sin(radians(lat2 - lat1) / 2), 2) +
            cos(radians(lat1)) * cos(radians(lat2)) * power(sin(radians(lng2 - lng1) / 2), 2)
        ))) * 1.3 / 25 * 60
    )::integer
$$;

-- -------------------------------------------------------- carts and orders
CREATE TABLE IF NOT EXISTS carts (              -- exactly one per user, one restaurant at a time
    user_id         uuid PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    restaurant_id   text REFERENCES restaurants,
    avoid_allergens text[] NOT NULL DEFAULT '{}',   -- extra allergens for this cart only
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS cart_items (
    user_id  uuid NOT NULL REFERENCES carts ON DELETE CASCADE,
    dish_id  text NOT NULL REFERENCES dishes,
    added_by text NOT NULL DEFAULT '',          -- guest name on group orders, '' = the owner
    quantity integer NOT NULL CHECK (quantity BETWEEN 1 AND 50),
    added_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, dish_id, added_by)
);

CREATE TABLE IF NOT EXISTS confirmations (      -- minted only by preview_order
    id          text PRIMARY KEY,
    user_id     uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    fingerprint text NOT NULL,                  -- hash of exactly what the user was shown
    total       integer NOT NULL,
    stage       integer NOT NULL DEFAULT 1 CHECK (stage IN (1, 2)),  -- 2 = second "yes" for an unusual order
    expires_at  timestamptz NOT NULL,
    used_at     timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- The order simulator needs no worker: the whole timeline is scheduled when the
-- order is placed, and the current status is whichever milestone has passed.
CREATE TABLE IF NOT EXISTS orders (
    id                  text PRIMARY KEY,
    user_id             uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    restaurant_id       text NOT NULL REFERENCES restaurants,
    confirmation_id     text NOT NULL UNIQUE REFERENCES confirmations,
    total               integer NOT NULL,
    address_line        text NOT NULL,
    eta_minutes         integer NOT NULL,
    placed_at           timestamptz NOT NULL,
    accepted_at         timestamptz NOT NULL,
    preparing_at        timestamptz NOT NULL,
    out_for_delivery_at timestamptz NOT NULL,
    delivered_at        timestamptz NOT NULL,
    cancelled_at        timestamptz
);
CREATE INDEX IF NOT EXISTS orders_user ON orders (user_id, placed_at DESC);
CREATE TABLE IF NOT EXISTS order_items (
    order_id  text NOT NULL REFERENCES orders ON DELETE CASCADE,
    dish_id   text NOT NULL REFERENCES dishes,
    added_by  text NOT NULL DEFAULT '',
    dish_name text NOT NULL,
    price     integer NOT NULL,                 -- price at order time
    quantity  integer NOT NULL,
    PRIMARY KEY (order_id, dish_id, added_by)
);

-- ------------------------------------------------------------ Genie, group
CREATE TABLE IF NOT EXISTS conversations (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    state      jsonb NOT NULL DEFAULT '{}',
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS conversations_user ON conversations (user_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS messages (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
    role            text NOT NULL CHECK (role IN ('user', 'assistant')),
    content         text NOT NULL,
    events          jsonb NOT NULL DEFAULT '[]',   -- tool trace and cards, replayed by the UI
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS messages_conversation ON messages (conversation_id, id);

CREATE TABLE IF NOT EXISTS group_links (
    code       text PRIMARY KEY,
    user_id    uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
