"""Declarative spec that wires the elastic_demand extension into Temoa."""

from __future__ import annotations

from pathlib import Path

from temoa.extensions.elastic_demand.core.model import register_model_components
from temoa.extensions.elastic_demand.data_manifest import build_manifest_items
from temoa.extensions.framework import ExtensionSpec

ELASTIC_DEMAND_EXTENSION = ExtensionSpec(
    extension_id='elastic_demand',
    owned_tables=('demand_elasticity', 'demand_base_price', 'output_elastic_demand'),
    regional_group_tables={},
    register_model_components=register_model_components,
    build_manifest_items=build_manifest_items,
    schema_sql_path=str(Path(__file__).parent / 'tables.sql'),
)
