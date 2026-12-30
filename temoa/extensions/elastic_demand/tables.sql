-- Schema for the elastic_demand extension: price-responsive end-use demands,
-- after the elastic demand formulation of TIMES (TIMESED).

-- The demand curve of an end-use demand around its projected value, for one
-- direction: 'down' lets the demand fall below the projection, 'up' lets it
-- rise above it. The demand may move by at most max_variation * demand, in
-- num_steps equal steps, each valued at its midpoint on the constant-elasticity
-- demand curve P = P0 * (D / D0) ** (-1 / elasticity). The elasticity is the
-- magnitude of the own-price elasticity (a positive number).
CREATE TABLE IF NOT EXISTS demand_elasticity
(
    region        TEXT    NOT NULL,
    period        INTEGER NOT NULL,
    commodity     TEXT    NOT NULL,
    direction     TEXT    NOT NULL,
    elasticity    REAL    NOT NULL,
    max_variation REAL    NOT NULL,
    num_steps     INTEGER NOT NULL,
    notes         TEXT,
    CHECK (direction IN ('down', 'up')),
    CHECK (elasticity > 0),
    CHECK (max_variation > 0),
    CHECK (direction = 'up' OR max_variation <= 1),
    CHECK (num_steps >= 1),
    PRIMARY KEY (region, period, commodity, direction)
);

-- The base price P0 of each elastic demand: the annual, undiscounted cost of
-- supplying one more unit of the demand in the period, in the model's cost
-- units per unit of demand. It is normally the dual of the demand constraint
-- of a reference run with fixed demands, converted with
-- temoa.extensions.elastic_demand.base_prices.
CREATE TABLE IF NOT EXISTS demand_base_price
(
    region    TEXT    NOT NULL,
    period    INTEGER NOT NULL,
    commodity TEXT    NOT NULL,
    price     REAL    NOT NULL,
    units     TEXT,
    notes     TEXT,
    PRIMARY KEY (region, period, commodity)
);

-- Results: the demand met after the elastic response, and the loss of consumer
-- surplus included in the objective (negative for a gain), discounted to the
-- base year like the other costs.
CREATE TABLE IF NOT EXISTS output_elastic_demand
(
    scenario     TEXT    NOT NULL,
    region       TEXT    NOT NULL,
    period       INTEGER NOT NULL,
    commodity    TEXT    NOT NULL,
    projected    REAL,
    decrease     REAL,
    increase     REAL,
    demand       REAL,
    welfare_cost REAL,
    PRIMARY KEY (scenario, region, period, commodity)
);
