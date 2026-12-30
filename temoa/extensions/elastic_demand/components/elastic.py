r"""Elastic end-use demands, after the TIMES elastic demand formulation (TIMESED).

An end-use demand :math:`DEM_{r,p,d}` with a demand curve may move away from its
projection. In each direction :math:`b` (``down`` or ``up``) the possible change,
:math:`V_{r,p,d,b} \cdot DEM_{r,p,d}`, is split into :math:`N_{r,p,d,b}` equal
steps, and the step variable :math:`\textbf{ELS}_{r,p,d,b,j}` is the amount used of
step :math:`j`:

.. math::

    0 \le \textbf{ELS}_{r,p,d,b,j} \le \frac{V_{r,p,d,b} \cdot DEM_{r,p,d}}{N_{r,p,d,b}}

The demand constraint of an elastic demand becomes (``elastic_demand_constraint``,
in place of the core ``demand_constraint``)

.. math::

    \sum_{I, T, V} \textbf{FOA}_{r,p,i,t,v,d}
    = DEM_{r,p,d} - \sum_j \textbf{ELS}_{r,p,d,\text{down},j}
    + \sum_j \textbf{ELS}_{r,p,d,\text{up},j}

and the objective adds the change of consumer surplus. Each step is valued at its
midpoint on the constant-elasticity demand curve through the base point
:math:`(DEM_{r,p,d}, P^0_{r,p,d})`, where :math:`P^0` is the base price (normally the
shadow price of the demand from a reference run with fixed demands) and
:math:`E_{r,p,d,b} > 0` the magnitude of the elasticity:

.. math::

    q_j = 1 \mp \left(j - \tfrac{1}{2}\right) \frac{V_{r,p,d,b}}{N_{r,p,d,b}},
    \qquad
    P_j = P^0_{r,p,d} \cdot q_j^{-1/E_{r,p,d,b}}

A step down costs the surplus lost, :math:`+P_j`; a step up gains the surplus,
:math:`-P_j`. Like a variable cost, the annual value is paid over the years of the
period and discounted to the base year.

The model stays linear. The welfare-maximising demand is reached when the cost of
supplying a further unit equals the price consumers would pay for it.
"""

from __future__ import annotations

from logging import getLogger
from typing import TYPE_CHECKING, cast

from pyomo.environ import quicksum, value

from temoa.components import commodities
from temoa.components.costs import add_period_cost, fixed_or_variable_cost

if TYPE_CHECKING:
    from pyomo.core import Expression

    from temoa.core.model import TemoaModel
    from temoa.extensions.elastic_demand.core.model import ElasticDemandModel
    from temoa.types import Commodity, ExprLike, Period, Region

logger = getLogger(__name__)

DOWN = 'down'
UP = 'up'

type CurveKey = tuple[Region, Period, Commodity, str]
type StepKey = tuple[Region, Period, Commodity, str, int]


def _curves(model: ElasticDemandModel) -> list[CurveKey]:
    """The demand curves given for demands the model has to meet."""
    return [
        cast('CurveKey', key)
        for key in model.elastic_demand_elasticity.sparse_keys()
        if (key[0], key[1], key[2]) in model.demand_constraint_rpc
    ]


def check_elastic_demand_data(model: TemoaModel) -> None:
    """Refuse incomplete or inconsistent elastic demand data, naming what is wrong."""
    m = cast('ElasticDemandModel', model)
    problems: list[str] = []
    curve_keys = set(m.elastic_demand_elasticity.sparse_keys())
    for name, param in (
        ('max_variation', m.elastic_demand_variation),
        ('num_steps', m.elastic_demand_steps),
    ):
        if set(param.sparse_keys()) != curve_keys:
            problems.append(f'demand_elasticity rows without a {name}')
    for key in curve_keys:
        r, p, d, b = key
        if (r, p, d) not in m.demand_constraint_rpc:
            problems.append(f'demand_elasticity {key}: there is no demand for {(r, p, d)}')
            continue
        if (r, p, d) not in m.elastic_demand_base_price:
            problems.append(
                f'demand_elasticity {key}: no demand_base_price for {(r, p, d)} (fill it from '
                'the duals of a reference run: temoa.extensions.elastic_demand.base_prices)'
            )
        elasticity = value(m.elastic_demand_elasticity[key])
        variation = (
            value(m.elastic_demand_variation[key]) if key in m.elastic_demand_variation else 1
        )
        steps = value(m.elastic_demand_steps[key]) if key in m.elastic_demand_steps else 1
        if elasticity <= 0:
            problems.append(f'demand_elasticity {key}: the elasticity must be positive')
        if variation <= 0 or (b == DOWN and variation > 1):
            problems.append(
                f'demand_elasticity {key}: max_variation must be > 0 (and <= 1 going down)'
            )
        if steps < 1 or int(steps) != steps:
            problems.append(f'demand_elasticity {key}: num_steps must be a positive integer')
    for r, p, d in m.elastic_demand_base_price.sparse_keys():
        if value(m.elastic_demand_base_price[r, p, d]) <= 0:
            problems.append(f'demand_base_price {(r, p, d)}: the price must be positive')
    if problems:
        msg = 'Elastic demand data refused:\n  ' + '\n  '.join(sorted(problems))
        logger.error(msg)
        raise ValueError(msg)


def elastic_demand_step_indices(model: TemoaModel) -> set[StepKey]:
    m = cast('ElasticDemandModel', model)
    return {
        (r, p, d, b, j)
        for (r, p, d, b) in _curves(m)
        for j in range(1, int(value(m.elastic_demand_steps[r, p, d, b])) + 1)
    }


def step_size(model: ElasticDemandModel, r: Region, p: Period, d: Commodity, b: str) -> float:
    """The size of each step of the curve, in units of the demand."""
    return (
        value(model.demand[r, p, d])
        * value(model.elastic_demand_variation[r, p, d, b])
        / value(model.elastic_demand_steps[r, p, d, b])
    )


def elastic_demand_step_bounds(
    model: TemoaModel, r: Region, p: Period, d: Commodity, b: str, _j: int
) -> tuple[float, float]:
    return 0.0, step_size(cast('ElasticDemandModel', model), r, p, d, b)


def step_price(
    model: ElasticDemandModel, r: Region, p: Period, d: Commodity, b: str, j: int
) -> float:
    """The annual price of step j: its midpoint on the constant-elasticity demand curve."""
    share = (j - 0.5) * value(model.elastic_demand_variation[r, p, d, b])
    share /= value(model.elastic_demand_steps[r, p, d, b])
    quantity = 1 - share if b == DOWN else 1 + share
    elasticity = value(model.elastic_demand_elasticity[r, p, d, b])
    return value(model.elastic_demand_base_price[r, p, d]) * quantity ** (-1 / elasticity)


def demand_change(model: TemoaModel, r: Region, p: Period, d: Commodity) -> Expression | float:
    """The net change of demand (r, p, d) from its projection: increases less decreases."""
    m = cast('ElasticDemandModel', model)
    steps = m.elastic_demand_steps_by_demand.get((r, p, d), ())
    return quicksum(
        (1 if b == UP else -1) * m.v_elastic_demand_step[r, p, d, b, j] for (b, j) in steps
    )


def elastic_demand_constraint_indices(model: TemoaModel) -> set[tuple[Region, Period, Commodity]]:
    m = cast('ElasticDemandModel', model)
    return {(r, p, d) for (r, p, d, _b, _j) in m.elastic_demand_step_rpdbj}


def elastic_demand_constraint(model: TemoaModel, r: Region, p: Period, d: Commodity) -> ExprLike:
    r"""The demand constraint of an elastic demand, in place of the core one.

    .. math::

        \sum_{I, T, V} \textbf{FOA}_{r,p,i,t,v,d}
        = DEM_{r,p,d} - \sum_j \textbf{ELS}_{r,p,d,\text{down},j}
        + \sum_j \textbf{ELS}_{r,p,d,\text{up},j}
    """
    supply = commodities.demand_supply(model, r, p, d)
    commodities.demand_constraint_error_check(supply, r, p, d)
    # variables on one side, so that the dual keeps the sign of a price (see
    # commodity_balance_constraint)
    return supply - demand_change(model, r, p, d) == value(model.demand[r, p, d])


def index_steps_by_demand(model: TemoaModel) -> None:
    m = cast('ElasticDemandModel', model)
    by_demand: dict[tuple[Region, Period, Commodity], list[tuple[str, int]]] = {}
    for r, p, d, b, j in m.elastic_demand_step_rpdbj:
        by_demand.setdefault((r, p, d), []).append((b, j))
    m.elastic_demand_steps_by_demand = by_demand


def period_welfare_cost(model: ElasticDemandModel, p: Period) -> Expression | float:
    """The loss of consumer surplus in period p, discounted to the base year like other costs."""
    p_0 = min(model.time_optimize)
    if value(model.myopic_discounting_year) != 0:
        p_0 = value(model.myopic_discounting_year)
    gdr = value(model.global_discount_rate)
    return quicksum(
        fixed_or_variable_cost(
            cap_or_flow=model.v_elastic_demand_step[r, pp, d, b, j],
            cost_factor=(1 if b == DOWN else -1) * step_price(model, r, pp, d, b, j),
            cost_years=value(model.period_length[pp]),
            global_discount_rate=gdr,
            p_0=p_0,
            p=pp,
        )
        for (r, pp, d, b, j) in model.elastic_demand_step_rpdbj
        if pp == p
    )


def append_welfare_costs(model: TemoaModel) -> None:
    """Add the change of consumer surplus to the objective, period by period."""
    m = cast('ElasticDemandModel', model)
    if not len(m.elastic_demand_step_rpdbj):
        return
    for p in m.time_optimize:
        cost = period_welfare_cost(m, p)
        if isinstance(cost, (int, float)):
            continue
        add_period_cost(m, p, cost)
