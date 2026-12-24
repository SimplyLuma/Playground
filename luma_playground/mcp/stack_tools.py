# SPDX-License-Identifier: Apache-2.0
"""MCP handlers for the project service stack and usage records."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..core.model import SERVICE_KINDS, Service, ServiceUsage
from ..core.paths import is_valid_id, slugify
from ..core.store import NotFound
from .protocol import Call, ToolError, ToolResult
from .validation import strings as _strings, text as _text

if TYPE_CHECKING:
    from .server import PlaygroundServer


SERVICE_SCHEMA = {
    "name": {"type": "string", "description": "\"Resend\""},
    "kind": {"type": "string", "enum": list(SERVICE_KINDS)},
    "provider": {"type": "string", "description": "Who runs it: \"Cloudflare R2\", \"AWS\"."},
    "purpose": {"type": "string", "description": "What it does for this project, in plain words: \"Sends booking confirmations and reminders\"."},
    "used_by": {"type": "array", "items": {"type": "string"}, "description": "The journeys or parts that use it."},
    "environments": {"type": "object", "additionalProperties": {"type": "string"},
                     "description": "{\"stage\": \"test mode\", \"live\": \"mail.kiln.example\"}. Descriptions or hostnames, never secrets."},
    "console_url": {"type": "string"}, "docs_url": {"type": "string"}, "plan": {"type": "string"},
    "monthly_budget": {"type": "number", "description": "Dollars a month."},
    "secrets": {"type": "array", "items": {"type": "string"}, "description": "Vault secret NAMES, like \"Email service key\". Never values."},
    "usage_source": {"type": "string", "description": "How usage is read: an adapter id (resend, cloudflare, aws, postgres, http) or manual."},
}

SERVICE_FIELDS = tuple(key for key, schema in SERVICE_SCHEMA.items() if schema.get("type") == "string")


def service_changes(args: dict) -> dict:
    """Apply shared service field normalization and semantic checks."""
    changes: dict[str, Any] = {}
    for key in SERVICE_FIELDS:
        if args.get(key) is not None:
            changes[key] = _text(args, key, limit=400)
    for key in ("used_by", "secrets"):
        if args.get(key) is not None:
            changes[key] = _strings(args, key)
    if args.get("environments") is not None:
        environments = args["environments"]
        if not isinstance(environments, dict) or not all(isinstance(v, str) for v in environments.values()):
            raise ToolError("environments is an object like {\"stage\": \"...\", \"live\": \"...\"}.")
        changes["environments"] = {str(k): v.strip() for k, v in environments.items() if v.strip()}
    if args.get("monthly_budget") is not None:
        budget = args["monthly_budget"]
        if not isinstance(budget, (int, float)) or isinstance(budget, bool) or budget < 0:
            raise ToolError("monthly_budget is a number of dollars, like 5.")
        changes["monthly_budget"] = float(budget)
    return changes


def _service_view(service: Service, latest_usage: ServiceUsage | None = None) -> dict:
    data = service.to_dict()
    if latest_usage is not None:
        data["latest_usage"] = latest_usage.to_dict()
    return data


def stack_list(server: PlaygroundServer, args: dict, _call: Call) -> ToolResult:
    notes = args.get("dependency_notes") or {}
    if not isinstance(notes, dict):
        raise ToolError("dependency_notes is an object of {package name: one-line why}.")
    if args.get("refresh_dependencies") or notes:
        server.store.refresh_dependencies({str(k): str(v) for k, v in notes.items()})
    stack = server.store.read_stack()
    latest = server.store.latest_service_usage({service.id for service in stack.services})
    data = {"services": [_service_view(service, latest.get(service.id)) for service in stack.services],
            "dependencies": [dependency.to_dict() for dependency in stack.dependencies]}
    return ToolResult(f"{len(stack.services)} services and {len(stack.dependencies)} packages.", data)


def stack_add_service(server: PlaygroundServer, args: dict, _call: Call) -> ToolResult:
    changes = service_changes(args)
    if not changes.get("name") or not changes.get("purpose"):
        raise ToolError("A service needs a name and a purpose in plain words.")
    service_id = _text(args, "id") or slugify(changes["name"], 40)
    if not is_valid_id(service_id):
        raise ToolError("id may use lowercase letters, numbers and hyphens only.")
    service = Service(id=service_id, name=changes["name"], added_by=server.who)
    for key, value in changes.items():
        setattr(service, key, value)
    service.provider = service.provider or service.name
    server.store.add_service(service)
    return ToolResult(f"Added {service.name} to the stack. Put its keys in the project vault, never in the folder.",
                      service.to_dict(), activity=f"Added {service.name} to the stack: {service.purpose}",
                      activity_kind="stack")


def stack_update_service(server: PlaygroundServer, args: dict, _call: Call) -> ToolResult:
    service_id = _text(args, "service_id", required=True)
    changes = service_changes(args)
    if not changes:
        raise ToolError("Nothing to change. Pass at least one field.")

    def change(service) -> None:
        for key, value in changes.items():
            setattr(service, key, value)

    try:
        service = server.store.update_service(service_id, change)
    except NotFound:
        raise ToolError(f"There's no service called {service_id}. playground_stack_list shows them.") from None
    return ToolResult(f"Updated {service.name}.", service.to_dict(),
                      activity=f"Updated {service.name} in the stack: {', '.join(k.replace('_', ' ') for k in changes)}",
                      activity_kind="stack")


def stack_remove_service(server: PlaygroundServer, args: dict, _call: Call) -> ToolResult:
    service_id = _text(args, "service_id", required=True)
    why = _text(args, "why", required=True)
    try:
        service = server.store.remove_service(service_id)
    except NotFound:
        raise ToolError(f"There's no service called {service_id}. playground_stack_list shows them.") from None
    return ToolResult(f"Removed {service.name} from the stack. Its usage history is kept.", service.to_dict(),
                      activity=f"Removed {service.name} from the stack: {why}", activity_kind="stack")


def usage_record(server: PlaygroundServer, args: dict, _call: Call) -> ToolResult:
    service_id = _text(args, "service_id", required=True)
    if server.store.read_stack().service(service_id) is None:
        raise ToolError(f"There's no service called {service_id}. Add it with playground_stack_add_service first.")
    metrics = args.get("metrics")
    if not isinstance(metrics, dict) or not metrics:
        raise ToolError("metrics is an object of numbers, like {\"emails_sent\": 412}.")
    if not all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in metrics.values()):
        raise ToolError("Usage numbers only: every metric must be a number.")
    cost = args.get("cost")
    if cost is not None and (not isinstance(cost, (int, float)) or isinstance(cost, bool)):
        raise ToolError("cost is a number, like 0.84.")
    usage = server.store.append_service_usage(ServiceUsage(
        service_id=service_id, period=_text(args, "period", required=True, limit=20), metrics=dict(metrics),
        cost=float(cost) if cost is not None else None, currency=_text(args, "currency") or "USD",
        source=_text(args, "source") or f"agent:{server.who}"))
    return ToolResult("Recorded the usage.", usage.to_dict(),
                      activity=f"Recorded usage for {service_id} ({usage.period})", activity_kind="usage")
