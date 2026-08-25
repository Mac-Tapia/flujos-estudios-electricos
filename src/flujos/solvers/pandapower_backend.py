"""Backend abierto pandapower con importacion opcional y resultados neutrales."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import replace
from typing import Any

from flujos.solvers.base import BusResult, LineResult, NetworkModel, PowerFlowResult


class PandapowerUnavailableError(RuntimeError):
    pass


class PandapowerSolver:
    name = "pandapower"

    def __init__(self, *, algorithm: str = "nr", max_iteration: int = 20) -> None:
        self.algorithm = algorithm
        self.max_iteration = max_iteration

    @staticmethod
    def _module() -> Any:
        try:
            import pandapower as pp
        except ImportError as exc:
            raise PandapowerUnavailableError(
                "pandapower no esta instalado; use pip install -e '.[open-grid]'"
            ) from exc
        return pp

    @staticmethod
    def _partitions(model: NetworkModel) -> list[NetworkModel]:
        adjacency: dict[str, set[str]] = defaultdict(set)
        for bus in model.buses:
            adjacency[bus.id]
        for branch in (*model.lines, *model.transformers):
            left = branch.from_bus if hasattr(branch, "from_bus") else branch.hv_bus
            right = branch.to_bus if hasattr(branch, "to_bus") else branch.lv_bus
            adjacency[left].add(right)
            adjacency[right].add(left)
        sources = [grid.bus for grid in model.external_grids]
        if len(sources) <= 1:
            return [model]
        # Partición multi-fuente por alimentador. Cada barra se asigna a la
        # salida de subestación más cercana topológicamente. Las ramas que unen
        # dos propietarios son amarres y quedan abiertas en el caso base.
        owner: dict[str, str] = {}
        queue = deque((source, source) for source in sources)
        while queue:
            node, source = queue.popleft()
            if node in owner:
                continue
            owner[node] = source
            queue.extend((neighbor, source) for neighbor in adjacency[node] if neighbor not in owner)
        feeder_buses = {source: {bus for bus, assigned in owner.items() if assigned == source} for source in sources}
        return [replace(
            model,
            name=f"{model.name} / feeder {source}",
            buses=tuple(item for item in model.buses if item.id in buses),
            lines=tuple(item for item in model.lines if item.from_bus in buses and item.to_bus in buses),
            transformers=tuple(item for item in model.transformers if item.hv_bus in buses and item.lv_bus in buses),
            loads=tuple(item for item in model.loads if item.bus in buses),
            generators=tuple(item for item in model.generators if item.bus in buses),
            external_grids=tuple(item for item in model.external_grids if item.bus == source),
            metadata={**model.metadata, "feeder_source": source},
        ) for source, buses in feeder_buses.items() if buses]

    def _solve_single(self, model: NetworkModel) -> PowerFlowResult:
        model.validate()
        pp = self._module()
        net = pp.create_empty_network(name=model.name, f_hz=model.frequency_hz)
        bus_index = {
            bus.id: pp.create_bus(net, vn_kv=bus.nominal_kv, name=bus.id) for bus in model.buses
        }
        line_index: dict[str, int] = {}
        for line in model.lines:
            line_index[line.id] = pp.create_line_from_parameters(
                net,
                from_bus=bus_index[line.from_bus],
                to_bus=bus_index[line.to_bus],
                length_km=line.length_km,
                r_ohm_per_km=line.r_ohm_per_km,
                x_ohm_per_km=line.x_ohm_per_km,
                c_nf_per_km=line.c_nf_per_km,
                max_i_ka=line.max_current_ka,
                name=line.id,
                in_service=line.in_service,
            )
        for transformer in model.transformers:
            pp.create_transformer_from_parameters(
                net,
                hv_bus=bus_index[transformer.hv_bus],
                lv_bus=bus_index[transformer.lv_bus],
                sn_mva=transformer.sn_mva,
                vn_hv_kv=next(
                    bus.nominal_kv for bus in model.buses if bus.id == transformer.hv_bus
                ),
                vn_lv_kv=next(
                    bus.nominal_kv for bus in model.buses if bus.id == transformer.lv_bus
                ),
                vk_percent=transformer.vk_percent,
                vkr_percent=transformer.vkr_percent,
                pfe_kw=0.0,
                i0_percent=0.0,
                name=transformer.id,
                in_service=transformer.in_service,
            )
        for load in model.loads:
            pp.create_load(
                net,
                bus=bus_index[load.bus],
                p_mw=load.p_mw,
                q_mvar=load.q_mvar,
                name=load.id,
                in_service=load.in_service,
            )
        for generator in model.generators:
            pp.create_gen(
                net,
                bus=bus_index[generator.bus],
                p_mw=generator.p_mw,
                vm_pu=generator.vm_pu,
                name=generator.id,
                in_service=generator.in_service,
            )
        for grid in model.external_grids:
            pp.create_ext_grid(
                net,
                bus=bus_index[grid.bus],
                vm_pu=grid.vm_pu,
                va_degree=grid.angle_deg,
            )
        attempted: list[str] = []
        last_error: Exception | None = None
        for algorithm, iterations in ((self.algorithm, self.max_iteration), ("bfsw", 100), ("iwamoto_nr", 60)):
            if algorithm in attempted:
                continue
            attempted.append(algorithm)
            try:
                pp.runpp(net, algorithm=algorithm, max_iteration=iterations, calculate_voltage_angles=True, init="flat")
                last_error = None
                break
            except Exception as exc:
                if type(exc).__name__ != "LoadflowNotConverged":
                    raise
                last_error = exc
        if last_error is not None:
            raise last_error
        buses = tuple(
            BusResult(
                bus_id=bus.id,
                voltage_pu=float(net.res_bus.at[index, "vm_pu"]),
                angle_deg=float(net.res_bus.at[index, "va_degree"]),
            )
            for bus, index in ((bus, bus_index[bus.id]) for bus in model.buses)
        )
        lines = tuple(
            LineResult(
                line_id=line.id,
                loading_percent=float(net.res_line.at[line_index[line.id], "loading_percent"]),
            )
            for line in model.lines
        )
        return PowerFlowResult(
            solver=self.name,
            converged=bool(net.converged),
            buses=buses,
            lines=lines,
            metadata={"algorithm": attempted[-1], "attempted_algorithms": ",".join(attempted), "pandapower_version": str(pp.__version__)},
        )

    def solve_power_flow(self, model: NetworkModel) -> PowerFlowResult:
        partitions = self._partitions(model)
        results: list[PowerFlowResult] = []
        failed_feeders: list[str] = []
        for partition in partitions:
            try:
                results.append(self._solve_single(partition))
            except Exception as exc:
                feeder = str(partition.metadata.get("feeder_source") or partition.name)
                failed_feeders.append(f"{feeder}: {exc}")
                results.append(PowerFlowResult(
                    solver=self.name,
                    converged=False,
                    buses=tuple(BusResult(item.id, float("nan"), float("nan")) for item in partition.buses),
                    lines=tuple(LineResult(item.id, float("nan")) for item in partition.lines),
                    metadata={"status": "not_converged", "error": str(exc)},
                ))
        bus_order = {item.id: index for index, item in enumerate(model.buses)}
        line_order = {item.id: index for index, item in enumerate(model.lines)}
        return PowerFlowResult(
            solver=self.name,
            converged=all(item.converged for item in results),
            buses=tuple(sorted((bus for item in results for bus in item.buses), key=lambda item: bus_order[item.bus_id])),
            lines=tuple(sorted((line for item in results for line in item.lines), key=lambda item: line_order[item.line_id])),
            metadata={**results[0].metadata, "partition_count": str(len(partitions)), "converged_feeders": str(len(partitions) - len(failed_feeders)), "failed_feeders": str(len(failed_feeders)), "failed_feeder_details": " | ".join(failed_feeders), "execution_mode": "feeders_multi_source" if len(partitions) > 1 else "single_network", "tie_policy": "open_between_feeders" if len(partitions) > 1 else "not_applicable"},
        )
