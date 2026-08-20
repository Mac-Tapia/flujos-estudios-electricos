"""Ingesta, calificación y consolidación de fuentes eléctricas."""

from .consolidator import ConsolidationError, consolidate_inputs, load_unified_model
from .network_builder import build_network_model, network_to_pinn_inputs

__all__ = [
    "ConsolidationError",
    "build_network_model",
    "consolidate_inputs",
    "load_unified_model",
    "network_to_pinn_inputs",
]
