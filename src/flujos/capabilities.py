"""Registro único de capacidades y motores abiertos de FLUJOS."""

from __future__ import annotations

from typing import Any


CAPABILITIES: dict[str, dict[str, Any]] = {
    "power_flow": {"label": "Flujo de potencia", "status": "available", "engines": ["pandapower", "GridLAB-D"]},
    "pinn_screening": {"label": "Preparación PINN/GNN", "status": "available", "engines": ["PyTorch", "NumPy"]},
    "pide": {"label": "Planeamiento 20 años y PIDE", "status": "available", "engines": ["SciPy", "pandas"]},
    "recloser_siting": {"label": "Preselección de reconectadores", "status": "available", "engines": ["NetworkX", "pandapower"]},
    "voltage_regulator_siting": {"label": "Preselección de reguladores", "status": "available", "engines": ["pandapower", "SciPy"]},
    "load_transfer": {"label": "Transferencia entre alimentadores", "status": "available", "engines": ["NetworkX", "pandapower"]},
    "short_circuit": {"label": "Cortocircuito", "status": "planned", "engines": ["pandapower"]},
    "time_series": {"label": "Series temporales", "status": "planned", "engines": ["pandapower", "GridLAB-D"]},
    "microgrid": {"label": "Microrred y despacho", "status": "planned", "engines": ["PyPSA", "SciPy"]},
    "optimization": {"label": "Optimización técnico-económica", "status": "planned", "engines": ["PyPSA", "SciPy"]},
    "sensitivity": {"label": "Sensibilidad y escenarios", "status": "planned", "engines": ["SALib", "SciPy"]},
    "reliability": {"label": "Confiabilidad", "status": "planned", "engines": ["NetworkX", "NumPy"]},
    "protection": {"label": "Coordinación de protecciones", "status": "planned", "engines": ["pandapower", "SciPy"]},
    "harmonics": {"label": "Armónicos", "status": "planned", "engines": ["OpenDSS"]},
    "dynamics": {"label": "Dinámica RMS/EMT", "status": "planned", "engines": ["OpenModelica"]},
}

SUPPORTED_STUDIES = {
    name for name, capability in CAPABILITIES.items() if capability["status"] == "available"
}


def public_capabilities() -> dict[str, Any]:
    return {
        "policy": "open-source-only",
        "commercial_references": ["ETAP", "CYME", "PowerFactory", "HOMER Pro", "MATLAB"],
        "runtime_dependency_on_commercial_software": False,
        "capabilities": CAPABILITIES,
    }
