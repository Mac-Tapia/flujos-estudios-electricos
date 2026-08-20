"""Utilidades compartidas (detección, logging, validación)."""

from flujos.utils.detection import (
    PowerFactoryInstall,
    find_installations,
    pick_installation,
    validate_python_compatibility,
)
from flujos.utils.logging_config import log_study_result, setup_logging
from flujos.utils.validation import compare_to_baseline, load_reference

__all__ = [
    "PowerFactoryInstall",
    "find_installations",
    "pick_installation",
    "validate_python_compatibility",
    "setup_logging",
    "log_study_result",
    "compare_to_baseline",
    "load_reference",
]
