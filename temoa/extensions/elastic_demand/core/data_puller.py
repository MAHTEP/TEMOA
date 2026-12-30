"""Results of the elastic_demand extension: the output_elastic_demand table."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, cast

from pyomo.environ import value

from temoa.components.costs import fixed_or_variable_cost
from temoa.extensions.elastic_demand.components.elastic import DOWN, step_price

if TYPE_CHECKING:
    from temoa._internal.table_writer import TableWriter
    from temoa.core.model import TemoaModel
    from temoa.extensions.elastic_demand.core.model import ElasticDemandModel
    from temoa.types import Commodity, Period, Region


def poll_elastic_demand_results(
    model: TemoaModel,
) -> dict[tuple[Region, Period, Commodity], dict[str, float]]:
    """Per elastic demand: its projection, the decrease and increase, and the welfare cost."""
    m = cast('ElasticDemandModel', model)
    p_0 = min(m.time_optimize)
    if value(m.myopic_discounting_year) != 0:
        p_0 = value(m.myopic_discounting_year)
    gdr = value(m.global_discount_rate)
    results: dict[tuple[Region, Period, Commodity], dict[str, float]] = {}
    for r, p, d, b, j in m.elastic_demand_step_rpdbj:
        amount = value(m.v_elastic_demand_step[r, p, d, b, j]) or 0.0
        row = results.setdefault(
            (r, p, d),
            {
                'projected': value(m.demand[r, p, d]),
                'decrease': 0.0,
                'increase': 0.0,
                'welfare_cost': 0.0,
            },
        )
        row['decrease' if b == DOWN else 'increase'] += amount
        row['welfare_cost'] += value(
            fixed_or_variable_cost(
                cap_or_flow=amount,
                cost_factor=(1 if b == DOWN else -1) * step_price(m, r, p, d, b, j),
                cost_years=value(m.period_length[p]),
                global_discount_rate=gdr,
                p_0=p_0,
                p=p,
            )
        )
    return results


def write_elastic_demand_results(
    model: TemoaModel, writer: TableWriter, iteration: int | None, epsilon: float = 1e-5
) -> None:
    scenario = writer._get_scenario_name(iteration)
    records = []
    for (r, p, d), row in sorted(poll_elastic_demand_results(model).items()):
        decrease = row['decrease'] if abs(row['decrease']) >= epsilon else 0.0
        increase = row['increase'] if abs(row['increase']) >= epsilon else 0.0
        records.append(
            {
                'scenario': scenario,
                'region': r,
                'period': p,
                'commodity': d,
                'projected': row['projected'],
                'decrease': decrease,
                'increase': increase,
                'demand': row['projected'] - decrease + increase,
                'welfare_cost': row['welfare_cost'],
            }
        )
    # the output database may be apart from the input one, without the extension tables
    writer.connection.execute(_output_table_sql())
    writer.connection.execute('DELETE FROM output_elastic_demand WHERE scenario == ?', (scenario,))
    writer._bulk_insert('output_elastic_demand', records)
    writer.connection.commit()


def _output_table_sql() -> str:
    """The CREATE TABLE statement of output_elastic_demand, from tables.sql."""
    schema = (Path(__file__).parents[1] / 'tables.sql').read_text(encoding='utf-8')
    start = schema.index('CREATE TABLE IF NOT EXISTS output_elastic_demand')
    return schema[start : schema.index(');', start) + 2]
