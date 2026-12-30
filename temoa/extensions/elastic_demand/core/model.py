"""Model components of the elastic_demand extension.

The parameters, the step variables and their index are registered early, before
the core demand constraint, which skips the elastic demands. Their own demand
constraint and the welfare term of the objective are added once the model is built.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from pyomo.environ import (
    BuildAction,
    BuildCheck,
    Constraint,
    NonNegativeIntegers,
    NonNegativeReals,
    Param,
    PositiveReals,
    Reals,
    Set,
    Var,
)

from temoa.extensions.elastic_demand.components import elastic

if TYPE_CHECKING:
    from temoa.core.model import TemoaModel
    from temoa.types import Commodity, Period, Region

    class ElasticDemandModel(TemoaModel):
        """TemoaModel extended with elastic demand components, for type checking."""

        elastic_demand_direction: Set
        elastic_demand_elasticity: Param
        elastic_demand_variation: Param
        elastic_demand_steps: Param
        elastic_demand_base_price: Param
        elastic_demand_check: BuildCheck
        elastic_demand_step_rpdbj: Set
        v_elastic_demand_step: Var
        elastic_demand_index_steps: BuildAction
        elastic_demand_constraint_rpc: Set
        elastic_demand_constraint: Constraint
        elastic_demand_append_costs: BuildAction
        elastic_demand_steps_by_demand: dict[
            tuple[Region, Period, Commodity], list[tuple[str, int]]
        ]


def register_early_components(model: TemoaModel) -> None:
    """The data, the steps and their variables: before the demand constraint reads them."""
    m = cast('ElasticDemandModel', model)
    m.elastic_demand_steps_by_demand = {}
    m.elastic_demand_direction = Set(initialize=[elastic.DOWN, elastic.UP])
    curve = (m.regions, m.time_optimize, m.commodity_demand, m.elastic_demand_direction)
    m.elastic_demand_elasticity = Param(*curve, domain=PositiveReals)
    m.elastic_demand_variation = Param(*curve, domain=PositiveReals)
    m.elastic_demand_steps = Param(*curve, domain=NonNegativeIntegers)
    m.elastic_demand_base_price = Param(
        m.regions, m.time_optimize, m.commodity_demand, domain=Reals
    )
    m.elastic_demand_check = BuildCheck(rule=_check)
    m.elastic_demand_step_rpdbj = Set(dimen=5, initialize=elastic.elastic_demand_step_indices)
    m.v_elastic_demand_step = Var(
        m.elastic_demand_step_rpdbj,
        domain=NonNegativeReals,
        bounds=elastic.elastic_demand_step_bounds,
    )
    m.elastic_demand_index_steps = BuildAction(rule=elastic.index_steps_by_demand)


def _check(model: TemoaModel) -> bool:
    elastic.check_elastic_demand_data(model)
    return True


def register_model_components(model: TemoaModel) -> None:
    """The demand constraints of the elastic demands, and the welfare term of the objective."""
    m = cast('ElasticDemandModel', model)
    m.elastic_demand_constraint_rpc = Set(
        dimen=3, initialize=elastic.elastic_demand_constraint_indices
    )
    m.elastic_demand_constraint = Constraint(
        m.elastic_demand_constraint_rpc, rule=elastic.elastic_demand_constraint
    )
    m.elastic_demand_append_costs = BuildAction(rule=elastic.append_welfare_costs)
