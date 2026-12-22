"""Adapt typed Uvyazka water networks to the Pandapipes hydraulic solver."""
import re

from .engineering_calculations import METHODS, PIPE_NETWORK_METHOD, output, quantity


def _record(value, fields, label):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise ValueError(f"{label}: expected exactly {', '.join(fields)}")
    return value


def _identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", value):
        raise ValueError("Network IDs must contain 1–80 ASCII letters, digits, dots, underscores or hyphens")
    return value


def _measure(item, field, label):
    try:
        value = quantity(item, field["unit"])
    except ValueError as exc:
        raise ValueError(f"{label}: {exc}") from exc
    if ((field["positive"] and value <= 0)
            or (field["minimum"] is not None and value < field["minimum"])
            or (field["maximum"] is not None and value > field["maximum"])):
        raise ValueError(f"{label}: value outside the declared domain")
    return value


def _rows(rows, fields, label, minimum, maximum):
    if not isinstance(rows, list) or not minimum <= len(rows) <= maximum:
        raise ValueError(f"Provide {minimum}–{maximum} {label}")
    index = {}
    for row in rows:
        row = _record(row, fields, label)
        key = _identifier(row["id"])
        if key in index:
            raise ValueError(f"Duplicate {label} ID: {key}")
        index[key] = {name: _measure(row[name], field, f"{key}.{name}") if isinstance(field, dict)
                      else _identifier(row[name]) for name, field in fields.items() if name != "id"}
    return index


def _check_topology(nodes, pipes, source_node):
    if source_node not in nodes:
        raise ValueError("The pressure source must refer to a declared node")
    neighbors = {key: set() for key in nodes}
    for key, pipe in pipes.items():
        start, end = pipe["from_node"], pipe["to_node"]
        if start not in nodes or end not in nodes or start == end:
            raise ValueError(f"{key}: pipe must connect two different declared nodes")
        neighbors[start].add(end)
        neighbors[end].add(start)
    seen = {source_node}
    pending = [source_node]
    while pending:
        new_nodes = neighbors[pending.pop()] - seen
        seen.update(new_nodes)
        pending.extend(new_nodes)
    if missing := nodes.keys() - seen:
        raise ValueError("Nodes disconnected from the pressure source: " + ", ".join(sorted(missing)))


def _normalized_rows(rows, fields):
    return [{"id": key, **{name: output(value, fields[name]["unit"]) if isinstance(fields[name], dict)
                            else value for name, value in row.items()}} for key, row in rows.items()]


def solve(inputs):
    definition = METHODS[PIPE_NETWORK_METHOD]
    inputs = _record(inputs, ("temperature", "source", "nodes", "pipes"), "Water network")
    temperature = _measure(inputs["temperature"], definition["fields"]["temperature"], "temperature")
    source = _record(inputs["source"], definition["source"], "Pressure source")
    source_node = _identifier(source["node"])
    source_pressure = _measure(source["pressure"], definition["source"]["pressure"], "source.pressure")
    node_fields, pipe_fields = definition["nodes"]["row"], definition["pipes"]["row"]
    nodes = _rows(inputs["nodes"], node_fields, "nodes", 2, 50)
    pipes = _rows(inputs["pipes"], pipe_fields, "pipes", 1, 100)
    _check_topology(nodes, pipes, source_node)

    try:
        import pandapipes as pp
        from pandapipes.pf.pipeflow_setup import PipeflowNotConverged
    except ImportError as exc:
        raise ValueError('Pandapipes is unavailable; install uvyazka[pipeflow] in the server environment') from exc

    net = pp.create_empty_network(fluid="water")
    density = float(net.fluid.get_density(temperature))
    junctions = {}
    for key, node in nodes.items():
        junctions[key] = pp.create_junction(net, pn_bar=source_pressure, tfluid_k=temperature,
                                           height_m=node["elevation"], name=key)
        if node["demand"]:
            pp.create_sink(net, junctions[key], mdot_kg_per_s=node["demand"] * density / 1000)
    pp.create_ext_grid(net, junctions[source_node], p_bar=source_pressure, type="p")
    branches = {
        key: pp.create_pipe_from_parameters(
            net, junctions[pipe["from_node"]], junctions[pipe["to_node"]],
            length_km=pipe["length"] / 1000, inner_diameter_mm=pipe["diameter"],
            k_mm=pipe["roughness"], loss_coefficient=pipe["local_loss"], name=key,
        ) for key, pipe in pipes.items()
    }

    options = dict(mode="hydraulics", friction_model="swamee-jain", max_iter_hyd=100,
                   tol_p=1e-8, tol_m=1e-8, use_numba=False)
    try:
        pp.pipeflow(net, **options)
    except PipeflowNotConverged as exc:
        raise ValueError("Pandapipes did not converge; check the network and boundary conditions") from exc
    if not net.converged:
        raise ValueError("Pandapipes did not converge; check the network and boundary conditions")

    results = {f"node_pressure.{key}": output(float(net.res_junction.at[index, "p_bar"]) * 100, "kPa")
               for key, index in junctions.items()}
    for key, index in branches.items():
        mass = float(net.res_pipe.at[index, "mdot_from_kg_per_s"])
        results[f"branch_mass_flow.{key}"] = output(mass, "kg/s")
        results[f"branch_volume_flow.{key}"] = output(mass / density * 1000, "l/s")
    normalized = {
        "temperature": output(temperature, "K"),
        "source": {"node": source_node, "pressure": output(source_pressure, "bar")},
        "nodes": _normalized_rows(nodes, node_fields),
        "pipes": _normalized_rows(pipes, pipe_fields),
    }
    trace = [{"name": key, "formula": f"Pandapipes {pp.__version__}", **value}
             for key, value in results.items()]
    solver = {"name": "pandapipes", "version": pp.__version__, "fluid": "water",
              "density": output(density, "kg/m3"), "settings": options, "converged": True}
    return normalized, results, trace, solver
