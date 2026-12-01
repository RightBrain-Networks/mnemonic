"""Read-only, progressively disclosed MCP command help."""

from __future__ import annotations

import json
from collections.abc import Mapping
from textwrap import wrap
from typing import TYPE_CHECKING, Annotated
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from mcp.types import Tool, ToolAnnotations
from pydantic import Field

from .command_catalog import command_groups, command_summary
from .help_details import DETAILS
from .help_guides import FIELD_NOTES, GUIDES
from .help_schema import (
    Schema,
    children,
    constraints,
    item_schema,
    locate,
    nonnull,
    resolve,
    scoped_schema,
    type_label,
    variants,
)
from .search_help import SEARCH_FIELD_NOTES, SEARCH_TOOLS

if TYPE_CHECKING:
    from .api import MnemonicAPI


def help_call(name: str = "", path: tuple[str, ...] = ()) -> str:
    topic = " ".join((name, *path)).strip()
    arguments = {"topic": topic} if topic else {}
    return "help(" + json.dumps(arguments, separators=(",", ":")) + ")"


_RESOURCE_TOPIC = "external_resource"
_RESOURCE_HELP_USAGE = (
    'Use help(topic="external_resource <project_id> <resource_id>") to read a resource description. '
    'Find both IDs with session_init() or list_external_resources(project_id).'
)


def resource_help_call(project_id: UUID, resource_id: UUID) -> str:
    return help_call(_RESOURCE_TOPIC, (str(project_id), str(resource_id)))


async def _resource_help(api: MnemonicAPI, parts: list[str]) -> str:
    if len(parts) != 3:
        return _RESOURCE_HELP_USAGE
    try:
        project_id, resource_id = (UUID(part) for part in parts[1:])
    except ValueError:
        return _RESOURCE_HELP_USAGE
    from .external_lease_tools import get_resource

    resource = await get_resource(api, project_id, resource_id)
    name = json.dumps(resource.name, ensure_ascii=False)
    if not resource.description.strip():
        return f"External resource {name}\nNo description provided."
    return f"External resource {name}\nHuman-authored description\n\n{resource.description}"


def _index(tools: dict[str, Tool]) -> str:
    lines = [
        "Mnemonic commands",
        "Call session_init() for orientation, a glossary and one-sentence command descriptions.",
        'Call help({"topic":"<command>"}) for arguments; append usage for workflow,',
        'field names to drill down, or schema for full JSON Schema. Example:',
        'help({"topic":"complete_work completion_evidence artifact_references"})',
        _RESOURCE_HELP_USAGE,
    ]
    lines += [group + ": " + ", ".join(name for name, _ in entries)
              for group, entries in command_groups(tools)]
    return "\n".join(lines)


def _fields(schema: Schema, root: Schema) -> list[str]:
    node = item_schema(schema, root)
    properties = node.get("properties", {})
    required = set(node.get("required", []))
    lines = []
    if required:
        lines.append("Required: " + "; ".join(
            name + ": " + type_label(value, root)
            for name, value in properties.items() if name in required
        ))
    optional = [name for name in properties if name not in required]
    if optional:
        lines.append("Optional: " + ", ".join(optional))
    if node.get("additionalProperties") is False:
        lines.append("Only the listed fields are accepted.")
    if choices := variants(node, root):
        selector = node.get("discriminator", {}).get("propertyName", "variant")
        lines.append(f"Choose {selector}: " + ", ".join(choices))
    return lines


def _notes(name: str, path: tuple[str, ...], schema: Schema, root: Schema) -> list[str]:
    lines = []
    description = resolve(schema, root).get("description")
    if path and description:
        lines.append(description)
    if path and name in SEARCH_TOOLS and path[-1] in SEARCH_FIELD_NOTES:
        lines.append(SEARCH_FIELD_NOTES[path[-1]])
    if len(path) > 1 and path[-1] == "client_operation_id":
        lines.append("Prepared upload intents require the helper's frozen client_operation_id; "
                     "never omit or regenerate it. Automatic minting applies only at tool top level.")
    elif path and path[-1] in FIELD_NOTES:
        lines.append(FIELD_NOTES[path[-1]])
    if not path and name == "complete_work":
        lines.append("Fresh calls also require job_completion_report and explicit "
                     "subagent_transcripts; include any active lease_token.")
    node = item_schema(schema, root)
    if node.get("title") == "CommandVerificationInput":
        lines.append(FIELD_NOTES["exit_code"])
    return lines


def _page(tool: Tool, path: tuple[str, ...], schema: Schema) -> str:
    root = tool.inputSchema
    lines = [" ".join((tool.name, *path))]
    if not path:
        lines.append(command_summary(tool.name))
    else:
        lines.append("Type: " + type_label(schema, root))
        if nonnull(schema, root).get("type") == "array":
            lines.append("Fields below describe each array item.")
        if limits := constraints(schema, root):
            lines.append(limits)
        node = resolve(schema, root)
        if "default" in node:
            default = json.dumps(node["default"], separators=(",", ":"))
            lines.append("Default: " + (default if len(default) <= 120 else "see schema"))
    lines += _notes(tool.name, path, schema, root) + _fields(schema, root)
    if children(schema, root):
        lines.append("Drill down: append a listed field/variant to topic.")
    if not path:
        lines.append("Workflow: " + help_call(tool.name, ("usage",)))
    else:
        lines.append("Up: " + help_call(tool.name, path[:-1]))
    lines.append("Full schema: " + help_call(tool.name, (*path, "schema")))
    return "\n".join(lines)


def _usage(tool: Tool, contracts: Mapping[str, str]) -> str:
    guide = GUIDES.get(tool.name)
    lines = [tool.name + " usage", guide[2] if guide else "See the command's registered description."]
    properties = tool.inputSchema.get("properties", {})
    if "client_operation_id" in properties or "claim_request_id" in properties:
        lines.append(FIELD_NOTES["client_operation_id"])
    if tool.name == "complete_work":
        lines.append("After an unknown outcome: at most one identical retry, then reconcile with safe "
                     "reads and request direction if still ambiguous.")
    if tool.name in DETAILS or contracts.get(tool.name):
        lines.append("Complete guidance: " + help_call(tool.name, ("details",)))
    lines.append("Arguments: " + help_call(tool.name))
    return "\n".join(lines)



def _details(tool: Tool, path: tuple[str, ...], contracts: Mapping[str, str]) -> str:
    contract = contracts.get(tool.name, "")
    extended = DETAILS.get(tool.name, "")
    reference = extended if contract in extended else f"{contract} {extended}".strip()
    if not reference:
        return "No extended guidance. Workflow: " + help_call(tool.name, ("usage",))
    pages = wrap(" ".join(reference.split()), width=1600,
                 break_long_words=False, break_on_hyphens=False)
    requested = path[1] if len(path) == 2 else "1" if len(path) == 1 else ""
    if not requested.isascii() or not requested.isdecimal() or not 1 <= int(requested) <= len(pages):
        return "Choose guidance page 1–" + str(len(pages)) + ": " + help_call(
            tool.name, ("details", "1"),
        )
    number = int(requested)
    lines = [f"{tool.name} complete guidance ({number}/{len(pages)})", pages[number - 1]]
    if number < len(pages):
        lines.append("Next: " + help_call(tool.name, ("details", str(number + 1))))
    lines.append("Arguments: " + help_call(tool.name))
    return "\n".join(lines)


def render_help(
    topic: str, tools: dict[str, Tool], *, contracts: Mapping[str, str] | None = None,
) -> str:
    contracts = contracts if contracts is not None else {}
    parts = topic.split()
    if not parts:
        return _index(tools)
    tool = tools.get(parts[0])
    if tool is None:
        return "Unknown command. Call " + help_call() + " to list commands."
    path = tuple(part.removesuffix("[]") for token in parts[1:] for part in token.split("."))
    if path == ("usage",):
        return _usage(tool, contracts)
    if path and path[0] == "details":
        return _details(tool, path, contracts)
    full_schema = bool(path and path[-1] == "schema")
    if full_schema:
        path = path[:-1]
    if len(path) > 12:
        return "Help paths support at most 12 levels. Start at " + help_call(tool.name) + "."
    location = locate(tool.inputSchema, path)
    if not location.complete:
        return "Unknown child topic; choose from the fields/variants below.\n" + _page(
            tool, location.path, location.schema,
        )
    if full_schema:
        return json.dumps(scoped_schema(location.schema, tool.inputSchema), separators=(",", ":"))
    return _page(tool, location.path, location.schema)


def register_help_tool(
    server: FastMCP, *, api: MnemonicAPI | None = None,
    contracts: Mapping[str, str] | None = None,
) -> None:
    @server.tool(
        annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                    idempotentHint=True, openWorldHint=api is not None),
        structured_output=False,
    )
    async def help(topic: Annotated[str, Field(max_length=400)] = "") -> str:
        """Compact command help. Use topic='external_resource <project_id> <resource_id>' for a resource description. Empty topic lists commands. topic='<command>' shows arguments; append usage for workflow, details for complete guidance, or field/variant names to drill down. topic='<command> schema' returns its full input JSON Schema; '<command> <field> schema' returns only that subtree. Example: topic='complete_work completion_evidence verification_results command'. Plain text, one page per call; schemas appear only on explicit request."""
        parts = topic.split()
        if api is not None and parts and parts[0] == _RESOURCE_TOPIC:
            return await _resource_help(api, parts)
        tools = {tool.name: tool for tool in await server.list_tools()}
        return render_help(topic, tools, contracts=contracts)
