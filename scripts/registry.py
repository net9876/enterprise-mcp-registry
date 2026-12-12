"""Validate a Git-backed MCP registry and compile an environment snapshot."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, FormatChecker, SchemaError
from yaml.constructor import ConstructorError

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = {
    "Agent": "agents",
    "Gateway": "gateways",
    "MCPServer": "mcp-servers",
    "API": "apis",
    "Tool": "tools",
    "Grant": "grants",
}
ENVIRONMENTS = ("dev", "prod")


class RegistryError(ValueError):
    """An invalid record, contract, or relationship."""


class RecordLoader(yaml.SafeLoader):
    """Load YAML records with string keys and reject duplicate keys."""


def unique_mapping(loader, node):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)
        if not isinstance(key, str) or key in mapping:
            raise ConstructorError(None, None, f"Invalid or duplicate key: {key!r}", key_node.start_mark)
        mapping[key] = loader.construct_object(value_node)
    return mapping


RecordLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, unique_mapping)


def sha256(document):
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def read_contract(root, tool):
    path = root / tool["contract"]
    if not path.resolve().is_relative_to((root / "contracts").resolve()):
        raise RegistryError(f"{tool['id']}: contract must stay within contracts/")
    contract = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(contract, dict) or set(contract) != {"inputSchema", "outputSchema"}:
        raise RegistryError(f"{path}: expected inputSchema and outputSchema")
    for label, schema in contract.items():
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise RegistryError(f"{path}: {label} must describe an object")
        Draft202012Validator.check_schema(schema)
    return contract


def load_registry(root):
    schema = json.loads((root / "schemas/record.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    records = {kind: {} for kind in FOLDERS}

    for kind, folder in FOLDERS.items():
        validator = Draft202012Validator(
            {"$defs": schema["$defs"], "$ref": f"#/$defs/{kind}"},
            format_checker=FormatChecker(),
        )
        directory = root / "registry" / folder
        if not directory.is_dir():
            raise RegistryError(f"Missing registry folder: {directory}")
        for path in sorted(directory.glob("*.yaml")):
            record = yaml.load(path.read_text(encoding="utf-8"), Loader=RecordLoader)
            error = next(validator.iter_errors(record), None)
            if error:
                location = ".".join(map(str, error.absolute_path)) or "<record>"
                raise RegistryError(f"{path}: {location}: {error.message}")
            if record["id"] != path.stem:
                raise RegistryError(f"{path}: filename must match record ID {record['id']!r}")
            records[kind][record["id"]] = record

    contracts = {
        tool_id: read_contract(root, tool)
        for tool_id, tool in records["Tool"].items()
    }
    validate_links(records)
    return records, contracts


def require_record(records, kind, record_id, source):
    try:
        return records[kind][record_id]
    except KeyError:
        raise RegistryError(f"{source}: unknown {kind} {record_id!r}") from None


def validate_links(records):
    principals = set()
    for agent in records["Agent"].values():
        key = (agent["environment"], agent["principal"])
        if key in principals:
            raise RegistryError(f"{agent['id']}: duplicate principal in {agent['environment']}")
        principals.add(key)

    if "direct" in records["Gateway"]:
        raise RegistryError("Gateway ID 'direct' is reserved for direct MCP connections")

    tool_names = set()
    for tool in records["Tool"].values():
        tool_id = tool["id"]
        server = require_record(records, "MCPServer", tool["server"], tool_id)
        require_record(records, "API", tool["api"], tool_id)
        key = (server["id"], tool["name"])
        if key in tool_names:
            raise RegistryError(f"{tool_id}: duplicate tool name on {server['id']}")
        tool_names.add(key)
        for environment in tool["environments"]:
            if environment not in server["deployments"]:
                raise RegistryError(f"{tool_id}: server has no {environment} deployment")

    granted = set()
    for grant in records["Grant"].values():
        grant_id = grant["id"]
        environment = grant["environment"]
        agent = require_record(records, "Agent", grant["agent"], grant_id)
        tool = require_record(records, "Tool", grant["tool"], grant_id)
        server = records["MCPServer"][tool["server"]]
        if agent["environment"] != environment or environment not in tool["environments"]:
            raise RegistryError(f"{grant_id}: agent or tool is outside the grant environment")
        deployment = server["deployments"][environment]
        if deployment["approval"] != "approved":
            raise RegistryError(f"{grant_id}: deployment is not approved")
        if tool["operation"] == "write" and not grant["requires_approval"]:
            raise RegistryError(f"{grant_id}: write tools require an approval check")
        key = (agent["id"], tool["id"], environment)
        if key in granted:
            raise RegistryError(f"{grant_id}: duplicate agent/tool grant for {environment}")
        granted.add(key)

        via = grant["via"]
        if via == "direct":
            if not deployment["allow_direct"]:
                raise RegistryError(f"{grant_id}: direct access is disabled for {server['id']}")
        else:
            gateway = require_record(records, "Gateway", via, grant_id)
            if gateway["environment"] != environment:
                raise RegistryError(f"{grant_id}: gateway is outside the grant environment")


def compile_snapshot(records, contracts, environment):
    deployments = {
        server_id: server["deployments"][environment]
        for server_id, server in records["MCPServer"].items()
        if environment in server["deployments"]
        and server["deployments"][environment]["approval"] == "approved"
    }
    gates = {
        gate_id: {"endpoint": entry["endpoint"], "routes": {}, "policies": []}
        for gate_id, entry in records["Gateway"].items()
        if entry["environment"] == environment
    }
    agents = {
        agent_id: {"principal": entry["principal"], "tools": []}
        for agent_id, entry in records["Agent"].items()
        if entry["environment"] == environment
    }
    direct = {}
    for grant in records["Grant"].values():
        if grant["environment"] != environment:
            continue
        agent = agents[grant["agent"]]
        tool = records["Tool"][grant["tool"]]
        server_id = tool["server"]
        route = {
            "server": server_id,
            "upstream": deployments[server_id]["endpoint"],
            "upstream_tool": tool["name"],
            "backend_api": tool["api"],
            "operation": tool["operation"],
            "data_classification": tool["data_classification"],
            "contract_sha256": sha256(contracts[tool["id"]]),
        }
        via = grant["via"]
        if via == "direct":
            published_name = tool["name"]
            destination = direct.setdefault(
                server_id, {"endpoint": route["upstream"], "routes": {}, "policies": []}
            )
        else:
            published_name = f"{server_id}.{tool['name']}"
            destination = gates[via]

        destination["routes"][published_name] = route
        destination["policies"].append({
            "grant": grant["id"],
            "agent": grant["agent"],
            "principal": agent["principal"],
            "tool": published_name,
            "requires_approval": grant["requires_approval"],
            "rate_limit": grant["rate_limit"],
        })
        agent["tools"].append({
            "endpoint": destination["endpoint"],
            "name": published_name,
            "via": via,
            "description": tool["description"],
            **contracts[tool["id"]],
        })
    snapshot = {
        "environment": environment,
        "default_policy": "deny",
        "approved_workloads": deployments,
        "gateways": gates,
        "direct_servers": direct,
        "agents": agents,
    }
    return {"snapshot_id": sha256(snapshot), **snapshot}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate")
    compile_cmd = commands.add_parser("compile")
    compile_cmd.add_argument("--environment", choices=ENVIRONMENTS, required=True)
    compile_cmd.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    try:
        records, contracts = load_registry(ROOT)
        if args.command == "validate":
            print(f"Validated {sum(map(len, records.values()))} registry records.")
            return 0
        snapshot = compile_snapshot(records, contracts, args.environment)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {args.output} ({snapshot['snapshot_id']})")
        return 0
    except (ValueError, OSError, yaml.YAMLError, SchemaError) as error:
        print(f"Registry error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
