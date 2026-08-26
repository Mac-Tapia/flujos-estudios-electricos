"""Planeamiento de distribución y preparación auditable del PIDE.

La API de este paquete sigue los artículos 5 a 18 de la norma PIDE: estudio
de largo plazo (20 años), cartera detallada de cuatro años, evaluación técnica
y económica, priorización y formatos 01-15.  Ningún resultado incompleto se
presenta como cumplimiento regulatorio.
"""

from .contracts import EvidenceStatus, PIDEProject, PIDEStudyInput
from .planner import build_pide_plan

__all__ = ["EvidenceStatus", "PIDEProject", "PIDEStudyInput", "build_pide_plan"]
