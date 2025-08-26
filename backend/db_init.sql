-- Enable UUIDs (optional but nice)
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Items master
CREATE TABLE IF NOT EXISTS items (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    sku TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    reorder_min INT NOT NULL DEFAULT 50,  -- default baseline: 50-70
    reorder_max INT NOT NULL DEFAULT 70,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Inventory snapshots (current level per item; keep historic too)
CREATE TABLE IF NOT EXISTS inventory_levels (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    on_hand INT NOT NULL CHECK (on_hand >= 0),
    as_of_date TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (item_id, as_of_date)
);

-- Daily sales (units per day per item)
CREATE TABLE IF NOT EXISTS sales_daily (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    sales_date DATE NOT NULL,
    units_sold INT NOT NULL CHECK (units_sold >= 0),
    UNIQUE (item_id, sales_date)
);

-- Inbound orders (open/closed)
CREATE TABLE IF NOT EXISTS inbound_orders (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    qty INT NOT NULL CHECK (qty > 0),
    eta DATE,
    status TEXT NOT NULL CHECK (status IN ('open','cancelled','received')) DEFAULT 'open',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Bulk orders (customer POs for next day or future)
CREATE TABLE IF NOT EXISTS bulk_orders (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    qty INT NOT NULL CHECK (qty > 0),
    due_date DATE NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Recommendations (one row per run per item)
CREATE TABLE IF NOT EXISTS recommendations (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    run_ts TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    action TEXT NOT NULL, -- 'buy', 'hold', 'stop_inbound', 'bulk_inbound'
    details JSONB NOT NULL, -- e.g. {"target_min":60,"target_max":80,"buy_qty":23}
    engine_note TEXT
);

-- Rule audit trail (optional, for transparency)
CREATE TABLE IF NOT EXISTS rules_log (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    item_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    run_ts TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    rule_name TEXT NOT NULL,
    fired BOOLEAN NOT NULL,
    note TEXT
);

-- Helpful views
CREATE OR REPLACE VIEW v_item_current AS
SELECT i.id AS item_id, i.sku, i.name,
       i.reorder_min, i.reorder_max,
       il.on_hand,
       il.as_of_date
FROM items i
LEFT JOIN LATERAL (
    SELECT on_hand, as_of_date
    FROM inventory_levels il
    WHERE il.item_id = i.id
    ORDER BY as_of_date DESC
    LIMIT 1
) il ON TRUE;

CREATE OR REPLACE VIEW v_item_sales_7d AS
SELECT i.id AS item_id, AVG(sd.units_sold)::INT AS avg_daily_sales
FROM items i
LEFT JOIN LATERAL (
    SELECT units_sold
    FROM sales_daily sd
    WHERE sd.item_id = i.id
      AND sd.sales_date >= CURRENT_DATE - INTERVAL '7 days'
) sd ON TRUE
GROUP BY i.id;
