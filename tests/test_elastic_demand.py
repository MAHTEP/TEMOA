"""Elastic demands (TIMES-style stepwise demand curves) against hand-worked results.

The model is the invented one-demand example of hurdle_rate.sql: supply has a
constant unit cost, so the shadow price of the demand is that cost. The base
price comes from a reference run with fixed demands. The elastic run then scales
every cost by k: going down, step j is taken while its price on the demand curve,
P0 * q_j ** (-1 / E), is below the new unit cost k * P0, that is while
q_j > k ** (-E); going up, while q_j < k ** (-E).
"""

import contextlib
import math
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from pyomo.environ import value

from temoa._internal.temoa_sequencer import TemoaSequencer
from temoa.core.config import TemoaConfig
from temoa.extensions.elastic_demand.base_prices import (
    base_prices_from_duals,
    pv_factor,
    write_base_prices,
)
from tests.conftest import TEST_DATA_PATH, _build_test_db

if TYPE_CHECKING:
    from temoa.extensions.elastic_demand.core.model import ElasticDemandModel
    from temoa.types import Commodity, Period, Region

gurobipy = pytest.importorskip('gurobipy')

ELASTICITY = 0.5
VARIATION = 0.5
STEPS = 10
PERIODS = [2020, 2035]
SOLVER = {'name': 'gurobi_direct', 'options': {'Threads': 1, 'Method': 1}}


def make_config(
    db: Path, tmp_path: Path, scenario: str, *, elastic: bool, save_duals: bool = False
) -> TemoaConfig:
    return TemoaConfig(
        scenario=scenario,
        scenario_mode='perfect_foresight',
        input_database=db,
        output_database=db,
        output_path=tmp_path,
        solver=SOLVER,
        time_sequencing='seasonal_timeslices',
        reserve_margin='static',
        silent=True,
        save_duals=save_duals or not elastic,
        extensions=['elastic_demand'] if elastic else None,
    )


def reference_db(tmp_path: Path, *, singleton: bool = False) -> Path:
    """The example model, its reference run, and the base prices from its duals."""
    db = tmp_path / 'elastic.sqlite'
    _build_test_db(db, [TEST_DATA_PATH / 'hurdle_rate.sql'])
    if singleton:
        with contextlib.closing(sqlite3.connect(db)) as con:
            for table in ['efficiency', 'cost_invest', 'cost_variable', 'loan_lifetime_process']:
                con.execute(f"DELETE FROM {table} WHERE tech = 'efficient'")
            con.execute("DELETE FROM lifetime_tech WHERE tech = 'efficient'")
            con.execute("DELETE FROM technology WHERE tech = 'efficient'")
            con.commit()
    TemoaSequencer(make_config(db, tmp_path, 'reference', elastic=False)).start()
    if singleton:
        # a singleton demand has no demand constraint, so no dual: its base price by hand,
        # the unit cost of supply (the reference cost of one unit of demand, made annual)
        with pytest.raises(ValueError, match='No duals of the demand constraint'):
            base_prices_from_duals(db, 'reference')
        with contextlib.closing(sqlite3.connect(db)) as con:
            ((cost,),) = con.execute(
                'SELECT total_system_cost FROM output_objective '
                "WHERE scenario = 'reference' AND objective_name = 'total_cost'"
            ).fetchall()
        write_base_prices(db, {('region', 2020, 'demand'): cost / pv_factor(2020, PERIODS, 0.02)})
    else:
        write_base_prices(db, base_prices_from_duals(db, 'reference'))
    return db


def add_curve(db: Path, direction: str, cost_scale: float) -> None:
    with contextlib.closing(sqlite3.connect(db)) as con:
        con.execute(
            'INSERT INTO demand_elasticity VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            ('region', 2020, 'demand', direction, ELASTICITY, VARIATION, STEPS, None),
        )
        con.execute('UPDATE cost_invest SET cost = cost * ?', (cost_scale,))
        con.execute('UPDATE cost_variable SET cost = cost * ?', (cost_scale,))
        con.commit()


def expected_change(direction: str, cost_scale: float) -> float:
    """The demand change by hand: the number of steps priced on the right side of k * P0."""
    threshold = cost_scale ** (-ELASTICITY)
    size = VARIATION / STEPS
    taken = 0
    for j in range(1, STEPS + 1):
        q = 1 - (j - 0.5) * size if direction == 'down' else 1 + (j - 0.5) * size
        if (direction == 'down' and q > threshold) or (direction == 'up' and q < threshold):
            taken += 1
    return taken * size


def welfare_by_hand(direction: str, steps_taken: int, base_price: float) -> float:
    size = VARIATION / STEPS
    total = 0.0
    for j in range(1, steps_taken + 1):
        q = 1 - (j - 0.5) * size if direction == 'down' else 1 + (j - 0.5) * size
        total += (1 if direction == 'down' else -1) * base_price * q ** (-1 / ELASTICITY) * size
    return total


@pytest.mark.parametrize(
    'direction,cost_scale,steps_taken',
    [('down', 2.0, 6), ('up', 0.5, 8)],
)
@pytest.mark.parametrize('singleton', [False, True])
def test_demand_moves_along_its_curve(
    tmp_path: Path, direction: str, cost_scale: float, steps_taken: int, singleton: bool
) -> None:
    db = reference_db(tmp_path, singleton=singleton)
    with contextlib.closing(sqlite3.connect(db)) as con:
        ((base_price,),) = con.execute('SELECT price FROM demand_base_price').fetchall()
        ((reference_cost,),) = con.execute(
            'SELECT total_system_cost FROM output_objective '
            "WHERE scenario = 'reference' AND objective_name = 'total_cost'"
        ).fetchall()
    pvf = pv_factor(2020, PERIODS, 0.02)
    # the base price is the annual unit cost: the reference cost over the years of the period
    assert base_price * pvf == pytest.approx(reference_cost, rel=1e-6)

    add_curve(db, direction, cost_scale)
    sequencer = TemoaSequencer(make_config(db, tmp_path, 'elastic', elastic=True))
    sequencer.start()

    change = expected_change(direction, cost_scale)
    assert change == pytest.approx(steps_taken * VARIATION / STEPS)
    demand = 1 - change if direction == 'down' else 1 + change
    welfare = welfare_by_hand(direction, steps_taken, base_price) * pvf
    with contextlib.closing(sqlite3.connect(db)) as con:
        row = con.execute(
            'SELECT projected, decrease, increase, demand, welfare_cost '
            "FROM output_elastic_demand WHERE scenario = 'elastic'"
        ).fetchone()
        ((total,),) = con.execute(
            'SELECT total_system_cost FROM output_objective '
            "WHERE scenario = 'elastic' AND objective_name = 'total_cost'"
        ).fetchall()
    projected, decrease, increase, met, welfare_cost = row
    assert projected == pytest.approx(1)
    assert met == pytest.approx(demand, rel=1e-6)
    assert (decrease if direction == 'down' else increase) == pytest.approx(change, rel=1e-6)
    assert welfare_cost == pytest.approx(welfare, rel=1e-6)
    # the objective: the scaled supply cost of the demand met, plus the welfare term
    assert total == pytest.approx(cost_scale * reference_cost * demand + welfare, rel=1e-6)
    model = sequencer.pf_solved_instance
    assert model is not None
    assert value(model.total_cost) == pytest.approx(total, rel=1e-6)


def test_no_response_at_base_prices(tmp_path: Path) -> None:
    """With costs as in the reference run, no step pays: the demand stays at its projection."""
    db = reference_db(tmp_path)
    with contextlib.closing(sqlite3.connect(db)) as con:
        for direction in ['down', 'up']:
            con.execute(
                'INSERT INTO demand_elasticity VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                ('region', 2020, 'demand', direction, ELASTICITY, VARIATION, STEPS, None),
            )
        con.commit()
    TemoaSequencer(make_config(db, tmp_path, 'elastic', elastic=True)).start()
    with contextlib.closing(sqlite3.connect(db)) as con:
        met, welfare = con.execute(
            "SELECT demand, welfare_cost FROM output_elastic_demand WHERE scenario = 'elastic'"
        ).fetchone()
    assert met == pytest.approx(1)
    assert welfare == pytest.approx(0, abs=1e-9)


@pytest.mark.parametrize('singleton', [False, True])
def test_base_price_from_an_elastic_reference_run(tmp_path: Path, singleton: bool) -> None:
    """A prohibitive provisional price: no step is taken, and the dual is the supply cost."""
    db = reference_db(tmp_path, singleton=singleton)
    with contextlib.closing(sqlite3.connect(db)) as con:
        ((r, p, d, price),) = con.execute(
            'SELECT region, period, commodity, price FROM demand_base_price'
        ).fetchall()
    write_base_prices(db, {(r, p, d): 100 * price})
    add_curve(db, 'down', 1.0)
    config = make_config(db, tmp_path, 'provisional', elastic=True, save_duals=True)
    TemoaSequencer(config).start()
    with contextlib.closing(sqlite3.connect(db)) as con:
        assert con.execute('SELECT decrease FROM output_elastic_demand').fetchall() == [(0,)]
    assert base_prices_from_duals(db, 'provisional') == {(r, p, d): pytest.approx(price)}


def test_missing_base_price_is_refused(tmp_path: Path) -> None:
    db = tmp_path / 'elastic.sqlite'
    _build_test_db(db, [TEST_DATA_PATH / 'hurdle_rate.sql'])
    with contextlib.closing(sqlite3.connect(db)) as con:
        con.execute(
            'INSERT INTO demand_elasticity VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            ('region', 2020, 'demand', 'down', ELASTICITY, VARIATION, STEPS, None),
        )
        con.commit()
    with pytest.raises(ValueError, match='no demand_base_price'):
        TemoaSequencer(make_config(db, tmp_path, 'elastic', elastic=True)).start()


def test_base_price_must_be_positive(tmp_path: Path) -> None:
    db = tmp_path / 'elastic.sqlite'
    _build_test_db(db, [TEST_DATA_PATH / 'hurdle_rate.sql'])
    key = ('region', 2020, 'demand')
    write_base_prices(db, {key: 5.0})
    write_base_prices(db, {key: 0.0})
    add_curve(db, 'down', 1.0)
    with contextlib.closing(sqlite3.connect(db)) as con:
        assert con.execute('SELECT count(*) FROM demand_base_price').fetchone() == (0,)
        con.execute('INSERT INTO demand_base_price VALUES (?, ?, ?, 0, NULL, NULL)', key)
        con.commit()
    with pytest.raises(ValueError, match='the price must be positive'):
        TemoaSequencer(make_config(db, tmp_path, 'elastic', elastic=True)).start()


def test_output_table_is_added_to_a_separate_database(tmp_path: Path) -> None:
    db = reference_db(tmp_path)
    add_curve(db, 'down', 2.0)
    output = tmp_path / 'output.sqlite'
    _build_test_db(output, [TEST_DATA_PATH / 'hurdle_rate.sql'])
    with contextlib.closing(sqlite3.connect(output)) as con:
        con.execute('DROP TABLE output_elastic_demand')
        con.commit()
    config = make_config(db, tmp_path, 'elastic', elastic=True)
    config.output_database = output
    TemoaSequencer(config).start()
    with contextlib.closing(sqlite3.connect(output)) as con:
        rows = con.execute('SELECT scenario, demand FROM output_elastic_demand').fetchall()
    assert rows == [('elastic', pytest.approx(0.7))]


def test_other_modes_are_refused(tmp_path: Path) -> None:
    db = tmp_path / 'x.sqlite'
    _build_test_db(db, [TEST_DATA_PATH / 'hurdle_rate.sql'])
    with pytest.raises(ValueError, match='elastic_demand'):
        TemoaConfig(
            scenario='elastic',
            scenario_mode='myopic',
            input_database=db,
            output_database=db,
            output_path=tmp_path,
            solver=SOLVER,
            silent=True,
            extensions=['elastic_demand'],
            myopic={'view_depth': 2, 'step_size': 1, 'evolving': False},
        )


def test_step_prices_follow_the_curve() -> None:
    """The midpoint prices, against the constant-elasticity curve P = P0 (D/D0)^(-1/E)."""
    from temoa.extensions.elastic_demand.components.elastic import step_price

    class Model:
        elastic_demand_variation = {('r', 1, 'd', 'down'): 0.4, ('r', 1, 'd', 'up'): 0.4}
        elastic_demand_steps = {('r', 1, 'd', 'down'): 4, ('r', 1, 'd', 'up'): 4}
        elastic_demand_elasticity = {('r', 1, 'd', 'down'): 0.8, ('r', 1, 'd', 'up'): 0.8}
        elastic_demand_base_price = {('r', 1, 'd'): 10.0}

    m = cast('ElasticDemandModel', Model())
    r, p, d = cast('tuple[Region, Period, Commodity]', ('r', 1, 'd'))
    # step midpoints: down 1 at 0.95, down 4 at 0.65, up 4 at 1.35 of the demand
    assert step_price(m, r, p, d, 'down', 1) == pytest.approx(10 * 0.95**-1.25)
    assert step_price(m, r, p, d, 'up', 4) == pytest.approx(10 * 1.35**-1.25)
    assert math.isclose(step_price(m, r, p, d, 'down', 4), 10 * 0.65**-1.25)


# ---------------------------------------------------------------------------------------------
# Utopia: many demands, periods and time slices, where results cannot be worked out by hand.
# The checks rest on LP duality instead. At the reference costs the duals are a subgradient of
# the supply cost in the demands, so no step can pay and the demands stay put. Under a policy,
# the welfare optimum costs no more than meeting the fixed demands, and the supply part of its
# objective is the cost of meeting, with fixed demands, the demand it chose.


def utopia_objective(db: Path, scenario: str) -> float:
    with contextlib.closing(sqlite3.connect(db)) as con:
        ((total,),) = con.execute(
            'SELECT total_system_cost FROM output_objective '
            "WHERE scenario = ? AND objective_name = 'total_cost'",
            (scenario,),
        ).fetchall()
    return float(total)


def raise_fuel_costs(db: Path, factor: float) -> None:
    with contextlib.closing(sqlite3.connect(db)) as con:
        con.execute("UPDATE cost_variable SET cost = cost * ? WHERE tech LIKE 'IMP%'", (factor,))
        con.commit()


def test_utopia(tmp_path: Path) -> None:
    from tests.legacy_test_values import ExpectedVals, test_vals

    db = tmp_path / 'utopia.sqlite'
    _build_test_db(db, [TEST_DATA_PATH / 'utopia_data.sql'])

    # reference run: the recorded utopia objective, and the base prices from its duals
    reference = TemoaSequencer(make_config(db, tmp_path, 'reference', elastic=False))
    reference.start()
    expected = test_vals['utopia'][ExpectedVals.OBJ_VALUE]
    assert utopia_objective(db, 'reference') == pytest.approx(expected, rel=1e-5)
    prices = base_prices_from_duals(db, 'reference')
    instance = reference.pf_solved_instance
    assert instance is not None
    demands = set(instance.demand_constraint_rpc)
    # every demand has a dual, but those served by a single process, which have no constraint
    assert set(prices) == demands - set(instance.singleton_demands)
    assert all(price > 0 for price in prices.values())
    write_base_prices(db, prices)
    with contextlib.closing(sqlite3.connect(db)) as con:
        con.executemany(
            'INSERT INTO demand_elasticity VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            [
                (r, p, d, direction, 0.5, 0.3, 20, None)
                for (r, p, d) in sorted(prices)
                for direction in ('down', 'up')
            ],
        )
        con.commit()

    # 1. at the reference costs: no step pays, every demand stays at its projection
    at_reference = TemoaSequencer(make_config(db, tmp_path, 'elastic_reference', elastic=True))
    at_reference.start()
    steps = cast('ElasticDemandModel', at_reference.pf_solved_instance).v_elastic_demand_step
    assert len(steps) == sum(2 * 20 for _ in prices)
    assert max(value(step) for step in steps.values()) == pytest.approx(0, abs=1e-6)
    with contextlib.closing(sqlite3.connect(db)) as con:
        rows = con.execute(
            'SELECT region, period, commodity, projected, demand, welfare_cost '
            "FROM output_elastic_demand WHERE scenario = 'elastic_reference'"
        ).fetchall()
    assert {(r, p, d) for r, p, d, *_ in rows} == set(prices)
    for *_, projected, met, welfare in rows:
        assert met == pytest.approx(projected, rel=1e-6)
        assert welfare == pytest.approx(0, abs=1e-6)
    assert utopia_objective(db, 'elastic_reference') == pytest.approx(expected, rel=1e-5)

    # 2. dearer fuel imports: the policy with fixed demands, then with elastic demands
    raise_fuel_costs(db, 3.0)
    TemoaSequencer(make_config(db, tmp_path, 'fixed_policy', elastic=False)).start()
    elastic_run = TemoaSequencer(make_config(db, tmp_path, 'elastic_policy', elastic=True))
    elastic_run.start()
    with contextlib.closing(sqlite3.connect(db)) as con:
        rows = con.execute(
            'SELECT region, period, commodity, projected, decrease, increase, demand, '
            "welfare_cost FROM output_elastic_demand WHERE scenario = 'elastic_policy'"
        ).fetchall()
    decrease = sum(row[4] for row in rows)
    welfare = sum(row[7] for row in rows)
    assert decrease > 1e-3, 'dearer fuels should lower some demand'
    for _r, _p, _d, projected, down, up, met, _w in rows:
        assert 0 <= down <= 0.3 * projected * (1 + 1e-9)
        assert 0 <= up <= 0.3 * projected * (1 + 1e-9)
        assert met == pytest.approx(projected - down + up, rel=1e-9)
    assert welfare > 0
    elastic_total = utopia_objective(db, 'elastic_policy')
    assert elastic_total <= utopia_objective(db, 'fixed_policy') * (1 + 1e-7)
    model = elastic_run.pf_solved_instance
    assert model is not None
    assert value(model.total_cost) == pytest.approx(elastic_total, rel=1e-6)

    # 3. the supply part of that objective: meeting the chosen demands as fixed demands
    with contextlib.closing(sqlite3.connect(db)) as con:
        con.executemany(
            'UPDATE demand SET demand = ? WHERE region = ? AND period = ? AND commodity = ?',
            [(met, r, p, d) for r, p, d, _pr, _do, _up, met, _w in rows],
        )
        con.commit()
    TemoaSequencer(make_config(db, tmp_path, 'fixed_at_elastic', elastic=False)).start()
    assert utopia_objective(db, 'fixed_at_elastic') == pytest.approx(
        elastic_total - welfare, rel=1e-5
    )
