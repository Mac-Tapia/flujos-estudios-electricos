"""
Bridge PowerFactory: conexión embebida, activación de proyecto, escenarios,
caché de objetos de red y orquestación de los seis estudios.

No hardcodea rutas ni el nombre del proyecto — lee desde flujos.config.
No modifica licencias.
"""

from __future__ import annotations

import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from flujos import config
from flujos.bridge.state_guard import PowerFactoryStateGuard, groups_from_network_cache
from flujos.contracts import StudyStatus, file_sha256, normalize_study_result, runtime_metadata
from flujos.utils.detection import (
    PowerFactoryInstall,
    find_installations,
    load_detected_paths,
    pick_installation,
    validate_python_compatibility,
)
from flujos.utils.logging_config import log_study_result, setup_logging


class PowerFactoryError(RuntimeError):
    """Error de API PowerFactory con mensaje claro."""


@dataclass
class NetworkCache:
    """Referencias cacheadas para minimizar llamadas COM/API."""

    buses: list[Any] = field(default_factory=list)
    lines: list[Any] = field(default_factory=list)
    transformers: list[Any] = field(default_factory=list)
    generators: list[Any] = field(default_factory=list)
    relays: list[Any] = field(default_factory=list)
    loads: list[Any] = field(default_factory=list)
    couplers: list[Any] = field(default_factory=list)
    feeders: list[Any] = field(default_factory=list)
    populated: bool = False

    def clear(self) -> None:
        self.buses.clear()
        self.lines.clear()
        self.transformers.clear()
        self.generators.clear()
        self.relays.clear()
        self.loads.clear()
        self.couplers.clear()
        self.feeders.clear()
        self.populated = False


@dataclass
class ScenarioInfo:
    name: str
    full_name: str
    kind: str  # "StudyCase" | "Variation" | "other"
    object: Any = None

    @property
    def key(self) -> str:
        """Clave única legible (carpeta/año) para exports — evita colisiones de loc_name."""
        parts = self.full_name.replace("\\", "/").split("/")
        # Quedarse con tramo tras "Study Cases..." si existe
        idx = next(
            (i for i, p in enumerate(parts) if "Study Cases" in p or p.endswith(".IntPrjfolder")),
            None,
        )
        if idx is not None and idx + 1 < len(parts):
            rel = parts[idx + 1 :]
        else:
            rel = parts[-3:] if len(parts) >= 3 else parts
        cleaned = []
        for p in rel:
            # quitar sufijos de clase PowerFactory
            for suf in (".IntCase", ".IntFolder", ".IntPrjfolder", ".IntScheme", ".IntSstage"):
                if p.endswith(suf):
                    p = p[: -len(suf)]
            cleaned.append(p)
        return "/".join(cleaned) if cleaned else self.name


class PowerFactoryBridge:
    """Conexión y orquestación de estudios sobre el proyecto configurado."""

    # Sin reintentos de conexión: `powerfactory.GetApplication()` es de un solo
    # uso por proceso (ver `connect`). La recuperación es relanzar el proceso.

    def __init__(
        self,
        *,
        show_gui: bool | None = None,
        allow_command_creation: bool = True,
    ) -> None:
        self._app: Any = None
        self._pf_module: Any = None
        self._install: PowerFactoryInstall | None = None
        self._cache = NetworkCache()
        self._original_case: Any = None
        self._show_gui = config.SHOW_GUI if show_gui is None else show_gui
        self._allow_command_creation = allow_command_creation
        self.logger = setup_logging(config.LOG_DIR)

    # ------------------------------------------------------------------ preflight
    def preflight(self) -> dict[str, Any]:
        """
        Checklist de prerequisitos sin abrir PowerFactory.
        Útil antes de connect() para mensajes claros (path, Python, proyecto).
        """
        config.load_config()
        checks: list[dict[str, Any]] = []
        ok = True

        def _add(name: str, passed: bool, detail: str) -> None:
            nonlocal ok
            if not passed:
                ok = False
            checks.append({"name": name, "ok": passed, "detail": detail})

        try:
            install = self._resolve_install()
            install_path = Path(install.path)
            _add(
                "install_path",
                install_path.is_dir(),
                str(install_path)
                if install_path.is_dir()
                else f"No existe: {install_path}. Ejecute scripts/detect_powerfactory.py",
            )
            exe = install_path / "PowerFactory.exe"
            _add(
                "powerfactory_exe",
                exe.is_file(),
                str(exe) if exe.is_file() else f"No se encontró PowerFactory.exe en {install_path}",
            )
            try:
                validate_python_compatibility(install)
                _add(
                    "python_compatibility",
                    True,
                    f"{sys.version.split()[0]} ({sys.executable}) compatible con "
                    f"{install.python_versions}",
                )
            except RuntimeError as exc:
                _add("python_compatibility", False, str(exc))

            tag = config.POWERFACTORY_PYTHON_VERSION or (
                f"{sys.version_info.major}.{sys.version_info.minor}"
            )
            bindings = install.bindings_dir(tag)
            if not bindings.is_dir():
                bindings = install.bindings_dir(
                    f"{sys.version_info.major}.{sys.version_info.minor}"
                )
            pf_py = bindings / "powerfactory.py"
            pf_pyd = next(bindings.glob("powerfactory*.pyd"), None) if bindings.is_dir() else None
            has_binding = bindings.is_dir() and (pf_py.is_file() or pf_pyd is not None)
            _add(
                "python_bindings",
                has_binding,
                str(bindings)
                if has_binding
                else f"Bindings ausentes en {bindings} (espere powerfactory.py/.pyd)",
            )
            self._install = install
        except Exception as exc:
            _add("install_resolve", False, str(exc))

        project = config.get_project_name()
        _add(
            "project_name",
            bool(project and project.strip()),
            project or "POWERFACTORY_PROJECT_NAME vacío (.env o detected_paths.json)",
        )
        pf_user = config.get_powerfactory_user()
        _add(
            "powerfactory_user",
            bool(pf_user and pf_user.strip()),
            pf_user or "POWERFACTORY_USER vacío; no se puede fijar la base de usuario",
        )
        detected = load_detected_paths(config.DETECTED_PATHS_FILE)
        _add(
            "detected_paths_file",
            detected is not None,
            str(config.DETECTED_PATHS_FILE)
            if detected
            else f"Falta {config.DETECTED_PATHS_FILE} — corra detect_powerfactory.py",
        )
        _add(
            "gui_mode",
            True,
            "Show (GUI)" if self._show_gui else "Hide (silent/embebido)",
        )

        result = {"ok": ok, "checks": checks, "project": project}
        if ok:
            self.logger.info("Preflight OK — proyecto=%s", project)
        else:
            failed = [c["name"] for c in checks if not c["ok"]]
            self.logger.error("Preflight FAIL — checks: %s", ", ".join(failed))
        return result

    @property
    def install_path(self) -> str | None:
        return self._install.path if self._install else None

    def network_inventory(self) -> dict[str, int]:
        """Conteo de objetos de red (requiere proyecto activo)."""
        cache = self.refresh_network_cache()
        return {
            "buses": len(cache.buses),
            "lines": len(cache.lines),
            "transformers": len(cache.transformers),
            "generators": len(cache.generators),
            "loads": len(cache.loads),
            "relays": len(cache.relays),
            "couplers": len(cache.couplers),
            "feeders": len(cache.feeders),
        }

    # ------------------------------------------------------------------ connection
    def connect(self) -> Any:
        """
        Detecta instalación, valida Python, importa powerfactory y
        obtiene la aplicación embebida (Hide por defecto).

        Un solo intento de `GetApplication()`: la API no admite un segundo
        llamado en el mismo proceso (ver comentario en el cuerpo).
        """
        config.load_config()
        pre = self.preflight()
        if not pre.get("ok"):
            failed = [
                f"{c['name']}: {c['detail']}" for c in pre["checks"] if not c["ok"]
            ]
            raise PowerFactoryError(
                "Preflight falló antes de abrir DigSILENT:\n  - "
                + "\n  - ".join(failed)
            )

        install = self._install or self._resolve_install()
        self._install = install

        bindings = install.bindings_dir(config.POWERFACTORY_PYTHON_VERSION or "")
        if not bindings.is_dir():
            tag = f"{sys.version_info.major}.{sys.version_info.minor}"
            bindings = install.bindings_dir(tag)
        if not bindings.is_dir():
            raise PowerFactoryError(
                f"No se encontró el directorio de bindings Python en {bindings}"
            )

        bindings_str = str(bindings)
        if bindings_str not in sys.path:
            sys.path.insert(0, bindings_str)

        try:
            import powerfactory as pf  # type: ignore
        except ImportError as exc:
            raise PowerFactoryError(
                f"No se pudo importar powerfactory desde {bindings_str}. "
                f"Verifique que el venv use Python "
                f"{config.POWERFACTORY_PYTHON_VERSION}."
            ) from exc

        self._pf_module = pf
        # GetApplication/GetApplicationExt es de un solo uso por proceso: si el primer intento
        # falla, PowerFactory responde al segundo con "PowerFactory cannot be
        # started again in the same process. Application will be terminated." —
        # es decir, reintentar in-process no recupera la conexión, la empeora.
        # Para recuperarse hay que relanzar el proceso Python.
        getter_label = "GetApplication()"
        try:
            app, getter_label = self._request_application(pf)
            last_detail = "" if app is not None else f"{getter_label} devolvió None"
        except Exception as exc:
            self.logger.warning("%s falló: %s", getter_label, exc)
            app = None
            last_detail = str(exc)

        if app is None:
            raise PowerFactoryError(
                f"No se pudo abrir DigSILENT PowerFactory. Detalle: {last_detail}. "
                "Causas típicas: licencia no disponible / Licence Manager apagado, "
                "otra instancia de PowerFactory bloqueando el API, o instalación "
                f"incompleta en {install.path}. "
                f"Llamada usada: {getter_label}. "
                "No se reintenta en este proceso: la API de PowerFactory solo "
                "permite una apertura por proceso y un segundo intento "
                "termina la aplicación. Cierre las instancias abiertas de "
                "PowerFactory, verifique el Licence Manager y vuelva a ejecutar "
                "el script (proceso nuevo). No se modificará la licencia."
            )

        try:
            if self._show_gui:
                app.Show()
            else:
                app.Hide()
        except Exception as exc:
            self.logger.warning(
                "Show/Hide falló (%s). Continuando en modo embebido.", exc
            )

        self._app = app
        self.logger.info(
            "Conectado a PowerFactory: %s (gui=%s)",
            install.path,
            self._show_gui,
        )
        return app

    def _request_application(self, pf: Any) -> tuple[Any, str]:
        """Realiza una única apertura, fijando el usuario si está configurado."""
        pf_user = config.get_powerfactory_user()
        if not pf_user:
            return pf.GetApplication(), "GetApplication()"
        getter = getattr(pf, "GetApplicationExt", None)
        if not callable(getter):
            raise PowerFactoryError(
                "Los bindings instalados no exponen GetApplicationExt(), "
                f"necesario para abrir el usuario '{pf_user}'."
            )
        return getter(pf_user), f"GetApplicationExt('{pf_user}')"

    def _resolve_install(self) -> PowerFactoryInstall:
        detected = load_detected_paths(config.DETECTED_PATHS_FILE)
        if detected and detected.get("selected"):
            sel = detected["selected"]
            path = sel["path"]
            if not Path(path).is_dir():
                raise PowerFactoryError(
                    f"La instalación en detected_paths.json no existe: {path}. "
                    "Ejecute: python scripts/detect_powerfactory.py"
                )
            return PowerFactoryInstall(
                path=path,
                name=sel.get("name") or Path(path).name,
                python_versions=list(sel.get("python_versions") or []),
            )

        path = config.POWERFACTORY_PATH
        installs = find_installations()
        if path:
            for inst in installs:
                if Path(inst.path).resolve() == Path(path).resolve():
                    return inst
            # override manual aunque no esté en el escaneo
            py_root = Path(path) / "Python"
            versions = (
                sorted(p.name for p in py_root.iterdir() if p.is_dir())
                if py_root.is_dir()
                else []
            )
            return PowerFactoryInstall(
                path=path, name=Path(path).name, python_versions=versions
            )

        return pick_installation(installs, prefer_latest=True)

    @property
    def app(self) -> Any:
        if self._app is None:
            raise PowerFactoryError("No hay conexión. Llame a connect() primero.")
        return self._app

    def disconnect(self) -> None:
        if self._app is not None:
            try:
                self._app.Hide()
            except Exception:
                pass
        self._app = None
        self._cache.clear()

    def show(self) -> None:
        self.app.Show()

    def hide(self) -> None:
        self.app.Hide()

    # ------------------------------------------------------------------ project
    def activate_project(self, project_name: str | None = None) -> Any:
        name = project_name or config.get_project_name()
        if not name or not str(name).strip():
            raise PowerFactoryError(
                "Nombre de proyecto vacío. Defina POWERFACTORY_PROJECT_NAME "
                "en .env o en config/detected_paths.json."
            )
        try:
            err = self.app.ActivateProject(name)
        except Exception as exc:
            raise PowerFactoryError(
                f"ActivateProject('{name}') lanzó excepción: {exc}. "
                "Verifique que el proyecto esté en el usuario activo de PowerFactory "
                "y que el nombre coincida exactamente (mayúsculas/espacios)."
            ) from exc
        if err != 0:
            raise PowerFactoryError(
                f"ActivateProject('{name}') falló con código {err}. "
                "Verifique que el proyecto exista en el usuario de PowerFactory "
                "(Data Manager → Projects). El nombre debe coincidir exactamente "
                f"con '{name}'."
            )
        prj = self.app.GetActiveProject()
        if prj is None:
            raise PowerFactoryError(
                f"Proyecto '{name}' no quedó activo tras ActivateProject (código 0). "
                "Posible desfase de usuario/workspace DigSILENT."
            )
        self.logger.info("Proyecto activo: %s", name)
        self._cache.clear()
        inv = self.network_inventory()
        if inv["buses"] == 0 and inv["lines"] == 0:
            self.logger.warning(
                "Proyecto activo pero sin ElmTerm/ElmLne relevantes. "
                "Active un Study Case con red calculable."
            )
        else:
            self.logger.info(
                "Inventario red: buses=%s lines=%s trafos=%s gens=%s loads=%s relays=%s",
                inv["buses"],
                inv["lines"],
                inv["transformers"],
                inv["generators"],
                inv["loads"],
                inv["relays"],
            )
        return prj

    def get_active_project(self) -> Any:
        prj = self.app.GetActiveProject()
        if prj is None:
            raise PowerFactoryError("No hay proyecto activo.")
        return prj

    # ------------------------------------------------------------------ scenarios
    def _get_contents_recursive(self, folder: Any, pattern: str) -> list[Any]:
        """Lista contenidos; intenta recursivo (2.º arg=1) y cae a no recursivo."""
        if folder is None:
            return []
        for args in ((pattern, 1), (pattern,)):
            try:
                items = folder.GetContents(*args)
                if items:
                    return list(items)
            except TypeError:
                continue
            except Exception:
                continue
        return []

    def list_scenarios(self) -> list[ScenarioInfo]:
        """Lista study cases / variantes de planificación (incluye subcarpetas)."""
        scenarios: list[ScenarioInfo] = []
        app = self.app
        seen: set[str] = set()

        def _add(obj: Any, kind: str) -> None:
            try:
                full = obj.GetFullName() if hasattr(obj, "GetFullName") else obj.loc_name
            except Exception:
                full = obj.loc_name
            key = str(full)
            if key in seen:
                return
            seen.add(key)
            scenarios.append(
                ScenarioInfo(
                    name=obj.loc_name,
                    full_name=str(full),
                    kind=kind,
                    object=obj,
                )
            )

        # Study cases (recursivo: el proyecto anida años en carpetas)
        try:
            folder = app.GetProjectFolder("study")
            for pattern in ("*.IntCase", "IntCase.IntCase", "IntCase"):
                found = self._get_contents_recursive(folder, pattern)
                if found:
                    for sc in found:
                        _add(sc, "StudyCase")
                    break
        except Exception as exc:
            self.logger.warning("No se pudieron listar IntCase: %s", exc)

        # Variations (expansión / etapas)
        try:
            var_folder = app.GetProjectFolder("scheme")
            for pattern in ("*.IntScheme", "IntScheme", "*.IntSstage"):
                found = self._get_contents_recursive(var_folder, pattern)
                for var in found:
                    _add(var, "Variation")
        except Exception as exc:
            self.logger.warning("No se pudieron listar IntScheme: %s", exc)

        if not scenarios:
            active = app.GetActiveStudyCase()
            if active is not None:
                _add(active, "StudyCase")
        return scenarios

    def activate_scenario(self, scenario: ScenarioInfo) -> None:
        obj = scenario.object
        if obj is None:
            raise PowerFactoryError(f"Escenario sin objeto: {scenario.name}")

        if scenario.kind == "StudyCase":
            active = self.app.GetActiveStudyCase()
            already = False
            if active is not None:
                try:
                    already = active == obj or (
                        getattr(active, "loc_name", None) == scenario.name
                        and active.GetFullName() == obj.GetFullName()
                    )
                except Exception:
                    already = active == obj
            if already:
                self.logger.info(
                    "Escenario ya activo: %s (%s) — se omite Activate()",
                    scenario.name,
                    scenario.kind,
                )
            else:
                err = obj.Activate()
                # Algunos builds devuelven 1 si ya estaba activo
                if err != 0:
                    active2 = self.app.GetActiveStudyCase()
                    if active2 is not None and (
                        active2 == obj or active2.loc_name == scenario.name
                    ):
                        self.logger.warning(
                            "Activate() código %s pero el caso '%s' quedó activo.",
                            err,
                            scenario.name,
                        )
                    else:
                        raise PowerFactoryError(
                            f"Activate() del study case '{scenario.name}' falló (código {err})."
                        )
        elif scenario.kind == "Variation":
            activate = getattr(obj, "Activate", None)
            if callable(activate):
                err = activate()
                if err not in (0, None):
                    raise PowerFactoryError(
                        f"Activate() de variación '{scenario.name}' falló (código {err})."
                    )
        self._cache.clear()
        self.logger.info("Escenario activo: %s (%s)", scenario.name, scenario.kind)

    def remember_original_case(self) -> None:
        self._original_case = self.app.GetActiveStudyCase()

    def restore_original_case(self) -> None:
        if self._original_case is not None:
            try:
                self._original_case.Activate()
            except Exception as exc:
                self.logger.warning("No se pudo restaurar caso original: %s", exc)

    @contextmanager
    def scenario_context(self, scenario: ScenarioInfo) -> Iterator[ScenarioInfo]:
        self.remember_original_case()
        try:
            self.activate_scenario(scenario)
            yield scenario
        finally:
            self.restore_original_case()

    # ------------------------------------------------------------------ cache / reset
    def refresh_network_cache(self) -> NetworkCache:
        """Cachea barras, líneas, TRs, gens, relés, cargas, acopladores y feeders."""
        app = self.app
        cache = self._cache
        cache.clear()

        def _collect(class_name: str) -> list[Any]:
            try:
                return list(app.GetCalcRelevantObjects(class_name) or [])
            except Exception:
                return []

        cache.buses = _collect("ElmTerm")
        cache.lines = _collect("ElmLne")
        cache.transformers = _collect("ElmTr2") + _collect("ElmTr3")
        cache.generators = _collect("ElmSym") + _collect("ElmGenstat") + _collect("ElmPvsys")
        cache.loads = _collect("ElmLod")
        cache.relays = _collect("ElmRelay")
        cache.couplers = _collect("ElmCoup") + _collect("StaSwitch")
        cache.feeders = _collect("ElmFeeder")
        cache.populated = True
        return cache

    @property
    def cache(self) -> NetworkCache:
        if not self._cache.populated:
            self.refresh_network_cache()
        return self._cache

    def preserve_operational_state(
        self,
        *,
        include_study_commands: bool = True,
        strict: bool = False,
    ) -> PowerFactoryStateGuard:
        """Crea un guard para restaurar el estado operativo al salir.

        La captura se limita a objetos ya existentes. En particular, la
        búsqueda de ``ComLdf``/``ComShc`` usa ``GetContents`` sobre el Study
        Case y nunca ``GetFromStudyCase``/``CreateObject``, para que preparar
        el guard no modifique el proyecto.
        """

        groups = groups_from_network_cache(self.cache)
        if include_study_commands:
            study_case = self.app.GetActiveStudyCase()
            command_specs = {
                "commands_ldf": "ComLdf",
                "commands_shc": "ComShc",
            }
            for group, class_name in command_specs.items():
                commands: list[Any] = []
                if study_case is not None:
                    for pattern in (f"*.{class_name}", class_name):
                        commands = self._get_contents_recursive(study_case, pattern)
                        if commands:
                            break
                groups[group] = commands
        return PowerFactoryStateGuard(
            groups,
            strict=strict,
            logger=self.logger,
        )

    def reset_study_case(self) -> None:
        """Resetea el caso de estudio a un estado inicial conocido (reproducibilidad)."""
        sc = self.app.GetActiveStudyCase()
        if sc is None:
            raise PowerFactoryError("No hay study case activo para resetear.")
        # Reinicializar cálculos / desactivar resultados previos si aplica
        for method_name in ("ResetCalculation", "ClearResults"):
            method = getattr(sc, method_name, None)
            if callable(method):
                try:
                    method()
                except Exception:
                    pass
        self._cache.clear()
        self.logger.info("Study case reseteado: %s", sc.loc_name)

    def _get_command(self, class_name: str) -> Any:
        if not self._allow_command_creation:
            study_case = self.app.GetActiveStudyCase()
            if study_case is None:
                raise PowerFactoryError(
                    f"No hay study case activo para buscar '{class_name}' en modo sin creación "
                    "(allow_command_creation=False)."
                )

            candidates: list[Any] = []
            seen: set[int] = set()
            for pattern in (f"*.{class_name}", class_name):
                for candidate in self._get_contents_recursive(study_case, pattern):
                    if id(candidate) not in seen:
                        candidates.append(candidate)
                        seen.add(id(candidate))

            details: list[str] = []
            for candidate in candidates:
                cls = ""
                try:
                    cls = candidate.GetClassName() or ""
                except Exception:
                    cls = ""
                execute = getattr(candidate, "Execute", None)
                class_matches = not cls or cls == class_name or cls.startswith(class_name)
                if callable(execute) and class_matches:
                    return candidate
                details.append(cls or type(candidate).__name__)

            if candidates:
                raise PowerFactoryError(
                    f"El objeto '{class_name}' existente no es un comando ejecutable "
                    f"(objetos={details}). Modo sin creación activo "
                    "(allow_command_creation=False): no se llamará CreateObject."
                )
            raise PowerFactoryError(
                f"No existe un comando ejecutable '{class_name}' en el study case activo. "
                "Modo sin creación activo (allow_command_creation=False): agréguelo y "
                "configúrelo previamente en PowerFactory."
            )

        cmd = self.app.GetFromStudyCase(class_name)
        if cmd is None:
            raise PowerFactoryError(
                f"No se encontró el comando '{class_name}' en el study case activo. "
                "Verifique que el estudio esté disponible en la licencia/instalación."
            )
        # GetFromStudyCase a veces devuelve una carpeta homónima sin Execute
        cls = ""
        try:
            cls = cmd.GetClassName() or ""
        except Exception:
            cls = ""
        if not callable(getattr(cmd, "Execute", None)) or (
            cls and cls != class_name and not cls.startswith(class_name)
        ):
            # Intentar crear el comando en el study case
            sc = self.app.GetActiveStudyCase()
            created = None
            if sc is not None and hasattr(sc, "CreateObject"):
                try:
                    created = sc.CreateObject(class_name, class_name)
                except Exception:
                    created = None
            if created is not None and callable(getattr(created, "Execute", None)):
                return created
            raise PowerFactoryError(
                f"'{class_name}' no es un comando ejecutable en este study case "
                f"(objeto={cls or type(cmd).__name__}). "
                "Puede no estar licenciado o no creado en el caso."
            )
        return cmd

    def _execute(self, cmd: Any, label: str) -> int:
        from flujos.studies._helpers import collect_pf_messages

        err = cmd.Execute()
        if err != 0:
            msgs = collect_pf_messages(self.app, limit=20)
            detail = f" Mensajes PF: {msgs}" if msgs else ""
            raise PowerFactoryError(
                f"{label}: Execute() falló con código {err}.{detail}"
            )
        return err

    # ------------------------------------------------------------------ study runners
    def run_loadflow(self) -> dict[str, Any]:
        from flujos.studies.load_flow import run as _run

        return _run(self)

    def run_shortcircuit(self) -> dict[str, Any]:
        from flujos.studies.short_circuit import run as _run

        return _run(self)

    def run_reliability(self) -> dict[str, Any]:
        from flujos.studies.reliability import run as _run

        return _run(self)

    def run_stability(self) -> dict[str, Any]:
        from flujos.studies.stability import run as _run

        return _run(self)

    def run_protection_coordination(self) -> dict[str, Any]:
        from flujos.studies.protection import run as _run

        return _run(self)

    def run_network_planning_optimization(self) -> dict[str, Any]:
        from flujos.studies.network_planning import run as _run

        return _run(self)

    def run_demand(self) -> dict[str, Any]:
        from flujos.studies.demand import run as _run

        return _run(self)

    def run_substation_siting(self) -> dict[str, Any]:
        from flujos.studies.substation_siting import run as _run

        return _run(self)

    def run_load_transfer(self) -> dict[str, Any]:
        from flujos.studies.load_transfer import run as _run

        return _run(self)

    def run_study(self, study_type: str) -> dict[str, Any]:
        """
        Ejecuta un estudio aislado: reset del caso → runner → log.
        Excepciones de API se convierten en dict ok=False (no tumba el lote).
        """
        runners = {
            "load_flow": self.run_loadflow,
            "short_circuit": self.run_shortcircuit,
            "reliability": self.run_reliability,
            "stability": self.run_stability,
            "protection_coordination": self.run_protection_coordination,
            "network_planning_optimization": self.run_network_planning_optimization,
            "demand": self.run_demand,
            "substation_siting": self.run_substation_siting,
            "load_transfer": self.run_load_transfer,
        }
        if study_type not in runners:
            raise PowerFactoryError(f"Tipo de estudio desconocido: {study_type}")

        active = self.app.GetActiveStudyCase()
        scenario_fallback = active.loc_name if active else "unknown"
        try:
            self.reset_study_case()
        except PowerFactoryError as exc:
            self.logger.warning("reset_study_case previo a %s: %s", study_type, exc)

        t0 = time.perf_counter()
        try:
            result = runners[study_type]()
        except PowerFactoryError as exc:
            elapsed = round(time.perf_counter() - t0, 2)
            self.logger.error(
                "Estudio %s falló (%.2fs): %s", study_type, elapsed, exc
            )
            result = {
                "status": StudyStatus.FAILED.value,
                "study": study_type,
                "scenario": scenario_fallback,
                "error": str(exc),
                "message": str(exc),
                "records": [],
                "violations": [],
                "elapsed_s": elapsed,
            }
        except Exception as exc:
            elapsed = round(time.perf_counter() - t0, 2)
            self.logger.exception(
                "Estudio %s excepción inesperada (%.2fs)", study_type, elapsed
            )
            result = {
                "status": StudyStatus.FAILED.value,
                "study": study_type,
                "scenario": scenario_fallback,
                "error": f"{type(exc).__name__}: {exc}",
                "message": str(exc),
                "records": [],
                "violations": [],
                "elapsed_s": elapsed,
            }
        else:
            result.setdefault("elapsed_s", round(time.perf_counter() - t0, 2))

        active = self.app.GetActiveStudyCase()
        scenario = result.get("scenario") or (active.loc_name if active else "unknown")
        result = normalize_study_result(result, study=study_type, scenario=str(scenario))
        ok = result["status"] == StudyStatus.SUCCESS.value
        if result.get("scenario_key"):
            scenario = result["scenario_key"]
        log_study_result(
            self.logger,
            study_type,
            str(scenario),
            ok=ok,
            message=str(result.get("message") or result.get("error") or ""),
            violations=list(result.get("violations") or []),
        )
        return result

    def run_all_studies_all_scenarios(
        self,
        study_types: tuple[str, ...] | None = None,
        scenarios: list[ScenarioInfo] | None = None,
    ) -> dict[str, Any]:
        """
        Itera años/escenarios, ejecuta los seis estudios en cada uno
        y consolida resultados indexados por escenario.
        """
        types = study_types or config.STUDY_TYPES
        sc_list = scenarios if scenarios is not None else self.list_scenarios()
        # Preferir solo StudyCase para la matriz principal (años/casos)
        study_cases = [s for s in sc_list if s.kind == "StudyCase"] or sc_list

        def _sort_key(s: ScenarioInfo) -> tuple:
            k = s.key.upper()
            # DIAGNOSTICO primero, luego SER Alt.1, SER Alt.2, ITC, resto
            if "DIAGNOSTICO" in k:
                pri = 0
            elif "SER ALT.1" in k or "SER ALT 1" in k:
                pri = 1
            elif "SER ALT.2" in k or "SER ALT 2" in k:
                pri = 2
            elif "ITC" in k:
                pri = 3
            else:
                pri = 9
            return (pri, s.key)

        study_cases = sorted(study_cases, key=_sort_key)

        consolidated: dict[str, Any] = {
            "project": config.get_project_name(),
            "metadata": {
                **runtime_metadata(),
                "powerfactory_installation": self._install.name if self._install else None,
                "powerfactory_path": self._install.path if self._install else None,
                "settings_sha256": file_sha256(config.CONFIG_DIR / "settings.yaml"),
                "norms_sha256": file_sha256(config.CONFIG_DIR / "norms.yaml"),
                "study_types": list(types),
            },
            "scenarios": {},
        }
        self.remember_original_case()
        total = len(study_cases)
        checkpoint = config.JSON_DIR / "studies_checkpoint.json"
        try:
            for i, sc in enumerate(study_cases, start=1):
                self.logger.info(
                    "=== Escenario %d/%d: %s ===", i, total, sc.key
                )
                self.activate_scenario(sc)
                scenario_results: dict[str, Any] = {}
                for st in types:
                    try:
                        scenario_results[st] = self.run_study(st)
                    except PowerFactoryError as exc:
                        self.logger.error("Error en %s / %s: %s", sc.key, st, exc)
                        scenario_results[st] = {
                            "status": StudyStatus.FAILED.value,
                            "ok": False,
                            "study": st,
                            "scenario": sc.key,
                            "error": str(exc),
                            "records": [],
                        }
                consolidated["scenarios"][sc.key] = scenario_results
                # Checkpoint parcial (reanudable / no pierde progreso)
                try:
                    import json

                    config.JSON_DIR.mkdir(parents=True, exist_ok=True)
                    checkpoint.write_text(
                        json.dumps(consolidated, indent=2, default=str),
                        encoding="utf-8",
                    )
                except Exception as exc:
                    self.logger.warning("No se pudo guardar checkpoint: %s", exc)
        finally:
            self.restore_original_case()
        return consolidated

    def run_recloser_siting(self, **kwargs: Any) -> dict[str, Any]:
        """Optimiza candidatos ya simulados; no materializa equipos sin aprobación."""
        from flujos.studies.recloser_siting import optimize_reclosers

        return optimize_reclosers(**kwargs)

    def run_voltage_regulator_siting(self, **kwargs: Any) -> dict[str, Any]:
        """Optimiza candidatos temporales validados en todos los escenarios."""
        from flujos.studies.voltage_regulator_siting import optimize_voltage_regulators

        return optimize_voltage_regulators(**kwargs)

    def run_integrated_network_planning(self, *args: Any, **kwargs: Any) -> Any:
        from flujos.planning.integrated import run_integrated_planning

        return run_integrated_planning(*args, **kwargs)


# ------------------------------------------------------------------ module-level API (requisito)
def connect(*, show_gui: bool | None = None) -> PowerFactoryBridge:
    bridge = PowerFactoryBridge(show_gui=show_gui)
    bridge.connect()
    return bridge


def activate_project(bridge: PowerFactoryBridge, project_name: str | None = None) -> Any:
    return bridge.activate_project(project_name)


def run_loadflow(bridge: PowerFactoryBridge) -> dict[str, Any]:
    return bridge.run_loadflow()


def run_shortcircuit(bridge: PowerFactoryBridge) -> dict[str, Any]:
    return bridge.run_shortcircuit()


def run_reliability(bridge: PowerFactoryBridge) -> dict[str, Any]:
    return bridge.run_reliability()


def run_stability(bridge: PowerFactoryBridge) -> dict[str, Any]:
    return bridge.run_stability()


def run_protection_coordination(bridge: PowerFactoryBridge) -> dict[str, Any]:
    return bridge.run_protection_coordination()


def run_network_planning_optimization(bridge: PowerFactoryBridge) -> dict[str, Any]:
    return bridge.run_network_planning_optimization()


def run_demand(bridge: PowerFactoryBridge) -> dict[str, Any]:
    return bridge.run_demand()


def run_substation_siting(bridge: PowerFactoryBridge) -> dict[str, Any]:
    return bridge.run_substation_siting()


def run_load_transfer(bridge: PowerFactoryBridge) -> dict[str, Any]:
    return bridge.run_load_transfer()


def run_recloser_siting(bridge: PowerFactoryBridge, **kwargs: Any) -> dict[str, Any]:
    return bridge.run_recloser_siting(**kwargs)


def run_voltage_regulator_siting(bridge: PowerFactoryBridge, **kwargs: Any) -> dict[str, Any]:
    return bridge.run_voltage_regulator_siting(**kwargs)


def run_integrated_network_planning(bridge: PowerFactoryBridge, *args: Any, **kwargs: Any) -> Any:
    return bridge.run_integrated_network_planning(*args, **kwargs)
