"""Base prices of elastic demands from the duals of a reference run.

The elastic demand formulation values each demand step against the base price
of the demand: what it costs the system to supply one more unit of it. That is
the shadow price of the demand constraint in a reference run with fixed demands
(as TIMES does with TIMESED). Run the reference scenario with
``save_duals = true``, without the elastic_demand extension, then convert its
duals with::

    python -m temoa.extensions.elastic_demand.base_prices INPUT_DB SCENARIO [--output-db DB]

The duals are in the units of the objective: present values discounted to the
first period, for one more unit of annual demand over all the years of the
period. They are converted here to annual, undiscounted prices, the form in
which the model then reads them (``demand_base_price``), so that they can also
be checked or edited by hand.
"""

from __future__ import annotations

import argparse
import contextlib
import re
import sqlite3
from logging import getLogger
from pathlib import Path

from temoa.components.costs import annuity_to_pv, fv_to_pv

logger = getLogger(__name__)

DUAL_NAME = re.compile(r'^(?:elastic_)?demand_constraint\[(.+)\]$')


def _split_index(index: str) -> tuple[str, int, str]:
    parts = [part.strip().strip('\'"') for part in index.split(',')]
    if len(parts) != 3:
        raise ValueError(f'Unexpected demand constraint index: {index!r}')
    return parts[0], int(parts[1]), parts[2]


def pv_factor(period: int, periods: list[int], discount_rate: float) -> float:
    """The present value, at the first period, of one unit a year over the years of the period."""
    length = periods[periods.index(period) + 1] - period
    to_start = fv_to_pv(discount_rate, period - periods[0])
    return float(annuity_to_pv(discount_rate, length) * to_start)


def base_prices_from_duals(
    input_db: Path, scenario: str, output_db: Path | None = None
) -> dict[tuple[str, int, str], float]:
    """The annual, undiscounted base price of each demand, from the duals of a scenario."""
    with contextlib.closing(sqlite3.connect(input_db)) as con:
        periods = [p for (p,) in con.execute("SELECT period FROM time_period WHERE flag = 'f'")]
        rate_row = con.execute(
            "SELECT value FROM metadata_real WHERE element = 'global_discount_rate'"
        ).fetchone()
    periods.sort()
    discount_rate = float(rate_row[0]) if rate_row else 0.0
    with contextlib.closing(sqlite3.connect(output_db or input_db)) as con:
        rows = con.execute(
            'SELECT constraint_name, dual FROM output_dual_variable WHERE scenario = ?',
            (scenario,),
        ).fetchall()
    prices: dict[tuple[str, int, str], float] = {}
    for name, dual in rows:
        match = DUAL_NAME.match(name)
        if not match or dual is None:
            continue
        r, p, d = _split_index(match.group(1))
        prices[r, p, d] = dual / pv_factor(p, periods, discount_rate)
    if not prices:
        raise ValueError(
            f"No duals of the demand constraint for scenario '{scenario}': run it with "
            'save_duals = true first. (A demand served by a single process has no demand '
            'constraint, hence no dual: enter its base price by hand.)'
        )
    return prices


def write_base_prices(
    input_db: Path, prices: dict[tuple[str, int, str], float], note: str | None = None
) -> None:
    """Write the positive prices to demand_base_price, replacing those of the same demands."""
    for key, price in prices.items():
        if price <= 0:
            logger.warning(
                'Base price of demand %s is %s: not written, as a demand curve needs a positive '
                'price.',
                key,
                price,
            )
    schema = (Path(__file__).parent / 'tables.sql').read_text(encoding='utf-8')
    with contextlib.closing(sqlite3.connect(input_db)) as con:
        con.executescript(schema)
        con.executemany(
            'DELETE FROM demand_base_price WHERE region = ? AND period = ? AND commodity = ?',
            list(prices),
        )
        con.executemany(
            'INSERT INTO demand_base_price (region, period, commodity, price, notes) '
            'VALUES (?, ?, ?, ?, ?)',
            [(r, p, d, price, note) for (r, p, d), price in sorted(prices.items()) if price > 0],
        )
        con.commit()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('input_db', type=Path, help='the input database of the model')
    parser.add_argument('scenario', help='the reference scenario, run with save_duals = true')
    parser.add_argument(
        '--output-db', type=Path, help='the output database of that run, if not the input one'
    )
    args = parser.parse_args(argv)
    prices = base_prices_from_duals(args.input_db, args.scenario, args.output_db)
    write_base_prices(args.input_db, prices, note=f'from the duals of {args.scenario}')
    written = sum(price > 0 for price in prices.values())
    print(f'Wrote {written} base prices to demand_base_price in {args.input_db}')


if __name__ == '__main__':
    main()
