"""Data-loading manifest for the elastic_demand extension."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from temoa.data_io.loader_manifest import LoadItem

if TYPE_CHECKING:
    from temoa.core.model import TemoaModel
    from temoa.extensions.elastic_demand.core.model import ElasticDemandModel


def build_manifest_items(model: TemoaModel) -> list[LoadItem]:
    m = cast('ElasticDemandModel', model)
    curve: dict[str, Any] = {
        'table': 'demand_elasticity',
        'is_table_required': False,
    }
    key = ['region', 'period', 'commodity', 'direction']
    return [
        LoadItem(component=m.elastic_demand_elasticity, columns=[*key, 'elasticity'], **curve),
        LoadItem(component=m.elastic_demand_variation, columns=[*key, 'max_variation'], **curve),
        LoadItem(component=m.elastic_demand_steps, columns=[*key, 'num_steps'], **curve),
        LoadItem(
            component=m.elastic_demand_base_price,
            table='demand_base_price',
            columns=['region', 'period', 'commodity', 'price'],
            is_table_required=False,
        ),
    ]
