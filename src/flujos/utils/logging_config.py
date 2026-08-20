"""Logging de ejecuciones: tipo de estudio, convergencia, violaciones."""

from __future__ import annotations

import logging
from pathlib import Path


def setup_logging(
    log_dir: Path | None = None,
    level: str = "INFO",
    *,
    name: str = "flujos",
) -> logging.Logger:
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    if not logger.handlers:
        fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
        stream = logging.StreamHandler()
        stream.setFormatter(fmt)
        logger.addHandler(stream)

        if log_dir is not None:
            fh = logging.FileHandler(log_dir / "flujos.log", encoding="utf-8")
            fh.setFormatter(fmt)
            logger.addHandler(fh)

    return logger


def log_study_result(
    logger: logging.Logger,
    study_type: str,
    scenario: str,
    *,
    ok: bool,
    message: str = "",
    violations: list[str] | None = None,
    max_violations_logged: int = 20,
) -> None:
    status = "OK" if ok else "FAIL"
    logger.info("study=%s scenario=%s status=%s %s", study_type, scenario, status, message)
    viols = violations or []
    for v in viols[:max_violations_logged]:
        logger.warning("study=%s scenario=%s violation=%s", study_type, scenario, v)
    if len(viols) > max_violations_logged:
        logger.warning(
            "study=%s scenario=%s … %d violaciones más (omitidas en log)",
            study_type,
            scenario,
            len(viols) - max_violations_logged,
        )
