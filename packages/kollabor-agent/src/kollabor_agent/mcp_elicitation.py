"""Ephemeral, connection-scoped user interactions requested by MCP servers."""

import asyncio
import copy
import ipaddress
import json
import secrets
import sys
import unicodedata
from array import array
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import corvus_regex_ecma262 as ecma
from jsonschema import Draft202012Validator, FormatChecker, validators
from jsonschema.exceptions import ValidationError
from mcp import types


def _compile_pattern(pattern: str):
    # The engine's string interface replaces literal lone surrogates in a
    # pattern. Reject them rather than silently changing what was requested.
    if any(0xD800 <= ord(char) <= 0xDFFF for char in pattern):
        raise ValueError("Unsupported MCP form pattern")
    return ecma.compile(pattern, "u", edition="es2020", timeout=0.025)


def _bounded_pattern(_validator: Any, pattern: str, instance: Any, _schema: Any):
    if not isinstance(instance, str):
        return
    try:
        encoding = "utf-16-le" if sys.byteorder == "little" else "utf-16-be"
        units = array("H", instance.encode(encoding, "surrogatepass"))
        matched = _compile_pattern(pattern).test(units)
    except (ecma.error, ValueError):
        matched = False
    if not matched:
        yield ValidationError("The value does not match the requested pattern")


_FormValidator = validators.extend(Draft202012Validator, {"pattern": _bounded_pattern})


@dataclass
class _Pending:
    owner: object
    view: dict[str, Any]
    schema: dict[str, Any] | None
    future: asyncio.Future
    operation: asyncio.Task | None


def _bounded_json(value: Any, limit: int) -> None:
    try:
        size = len(json.dumps(value, ensure_ascii=True, allow_nan=False).encode())
    except (TypeError, ValueError, RecursionError):
        raise ValueError("Invalid MCP interaction data") from None
    if size > limit:
        raise ValueError("MCP interaction data is too large")


def _choices(value: Any, key: str) -> None:
    if not isinstance(value, list) or not 0 < len(value) <= 128:
        raise ValueError("Unsupported MCP form choices")
    if key == "enum":
        if any(not isinstance(item, str) or len(item) > 1024 for item in value):
            raise ValueError("Unsupported MCP form choices")
    elif any(not isinstance(item, dict) or set(item) - {"const", "title"}
             or not isinstance(item.get("const"), str) or len(item["const"]) > 1024
             or ("title" in item and not isinstance(item["title"], str)) for item in value):
        raise ValueError("Unsupported MCP form choices")


def _form_schema(raw: Any) -> dict[str, Any]:
    _bounded_json(raw, 32768)
    if not isinstance(raw, dict) or raw.get("type") != "object" or set(raw) - {"type", "properties", "required"}:
        raise ValueError("Unsupported MCP form schema")
    properties, required = raw.get("properties", {}), raw.get("required", [])
    if (not isinstance(properties, dict) or len(properties) > 32 or not isinstance(required, list)
            or any(not isinstance(name, str) or name not in properties for name in required)):
        raise ValueError("Unsupported MCP form schema")
    common = {"type", "title", "description", "default"}
    for name, field in properties.items():
        if not isinstance(name, str) or not name or len(name) > 256 or not isinstance(field, dict):
            raise ValueError("Unsupported MCP form schema")
        kind = field.get("type")
        if not isinstance(kind, str):
            raise ValueError("Unsupported MCP form schema")
        allowed = common.copy()
        if kind == "string":
            allowed |= {"minLength", "maxLength", "format", "enum", "enumNames", "oneOf", "pattern"}
            if "pattern" in field:
                pattern = field["pattern"]
                if not isinstance(pattern, str) or len(pattern) > 512:
                    raise ValueError("Unsupported MCP form pattern")
                try:
                    _compile_pattern(pattern)
                except (ecma.error, ValueError):
                    raise ValueError("Unsupported MCP form pattern") from None
            if "format" in field and (not isinstance(field["format"], str)
                                      or field["format"] not in {"email", "uri", "date", "date-time"}):
                raise ValueError("Unsupported MCP form format")
            for key in ("enum", "oneOf"):
                if key in field:
                    _choices(field[key], key)
            if "enumNames" in field:
                names, choices = field["enumNames"], field.get("enum")
                if (not isinstance(names, list) or not isinstance(choices, list) or len(names) != len(choices)
                        or any(not isinstance(name, str) for name in names)):
                    raise ValueError("Unsupported MCP form choices")
        elif kind in {"number", "integer"}:
            allowed |= {"minimum", "maximum"}
        elif kind == "boolean":
            pass
        elif kind == "array":
            allowed |= {"minItems", "maxItems", "items"}
            items = field.get("items")
            if not isinstance(items, dict):
                raise ValueError("Unsupported MCP form schema")
            if set(items) == {"type", "enum"} and items.get("type") == "string":
                _choices(items["enum"], "enum")
            elif set(items) == {"anyOf"}:
                _choices(items["anyOf"], "anyOf")
            else:
                raise ValueError("Unsupported MCP form schema")
        else:
            raise ValueError("Unsupported MCP form schema")
        if set(field) - allowed:
            raise ValueError("Unsupported MCP form schema")
        if any(key in field and not isinstance(field[key], str) for key in ("title", "description")):
            raise ValueError("Unsupported MCP form schema")
    schema = {**copy.deepcopy(raw), "additionalProperties": False}
    try:
        # jsonschema's own meta-schema checker uses Python regex syntax. The
        # patterns above were already checked using the ECMAScript grammar.
        meta_schema = copy.deepcopy(schema)
        for field in meta_schema.get("properties", {}).values():
            field.pop("pattern", None)
        Draft202012Validator.check_schema(meta_schema)
    except Exception:
        raise ValueError("Unsupported MCP form schema") from None
    return schema


def _safe_url(value: Any) -> str:
    if (not isinstance(value, str) or not value or len(value) > 8192 or "\\" in value
            or any(char.isspace() or unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for char in value)):
        raise ValueError("Invalid MCP interaction URL")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        _ = parsed.port
        if not host or "@" in parsed.netloc:
            raise ValueError
        if parsed.scheme != "https":
            try:
                loopback = ipaddress.ip_address(host).is_loopback
            except ValueError:
                loopback = host.lower() == "localhost"
            if parsed.scheme != "http" or not loopback:
                raise ValueError
    except ValueError:
        raise ValueError("Invalid MCP interaction URL") from None
    return value


class MCPElicitationBroker:
    """Keep untrusted requests and user answers in memory for one integration."""

    def __init__(self, *, timeout: float = 120.0, max_pending: int = 16):
        self.timeout = timeout
        self.max_pending = max_pending
        self.changed = asyncio.Event()
        self._pending: dict[str, _Pending] = {}

    async def request(
        self, server: str, owner: object, params: Any, *, operation: asyncio.Task | None = None,
    ) -> types.ElicitResult:
        if owner is None or not isinstance(server, str) or not server or len(server) > 4096:
            raise ValueError("Invalid MCP server")
        message = getattr(params, "message", None)
        if not isinstance(message, str) or len(message) > 4096:
            raise ValueError("Invalid MCP interaction message")
        mode = getattr(params, "mode", "form")
        view: dict[str, Any] = {"server": server, "mode": mode, "message": message}
        schema = None
        if mode == "form":
            schema = _form_schema(getattr(params, "requested_schema", None))
            view["schema"] = copy.deepcopy(schema)
        elif mode == "url":
            view["url"] = _safe_url(getattr(params, "url", None))
        else:
            raise ValueError("Unsupported MCP interaction mode")
        if len(self._pending) >= self.max_pending:
            raise ValueError("Too many pending MCP interactions")
        request_id = secrets.token_urlsafe(24)
        while request_id in self._pending:
            request_id = secrets.token_urlsafe(24)
        view["id"] = request_id
        future = asyncio.get_running_loop().create_future()

        def operation_ended(_task: asyncio.Task) -> None:
            if not future.done():
                future.set_result(types.ElicitResult(action="cancel"))

        if operation is not None:
            if operation.done():
                return types.ElicitResult(action="cancel")
            operation.add_done_callback(operation_ended)
        self._pending[request_id] = _Pending(owner, view, schema, future, operation)
        self.changed.set()
        try:
            async with asyncio.timeout(self.timeout):
                return await future
        except TimeoutError:
            return types.ElicitResult(action="cancel")
        finally:
            if operation is not None:
                operation.remove_done_callback(operation_ended)
            self._pending.pop(request_id, None)
            self.changed.set()

    def list_pending(self, owner: object) -> list[dict[str, Any]]:
        return [
            copy.deepcopy(item.view) for item in self._pending.values()
            if item.owner is owner and not item.future.done()
            and (item.operation is None or not item.operation.done())
        ]

    def respond(self, owner: object, request_id: str, action: str, content: Any) -> bool:
        item = self._pending.get(request_id)
        if (item is None or item.owner is not owner or item.future.done()
                or (item.operation is not None and item.operation.done())):
            return False
        if action not in {"accept", "decline", "cancel"}:
            raise ValueError("Invalid MCP interaction action")
        if action == "accept" and item.schema is not None:
            _bounded_json(content, 65536)
            if not isinstance(content, dict):
                raise ValueError("Invalid MCP form response")
            validator = _FormValidator(item.schema, format_checker=FormatChecker())
            if not validator.is_valid(content):
                raise ValueError("Invalid MCP form response")
            result = types.ElicitResult(action="accept", content=content)
        else:
            if content is not None:
                raise ValueError("Unexpected MCP interaction content")
            result = types.ElicitResult(action=action)
        item.future.set_result(result)
        self.changed.set()
        return True

    async def cancel_owner(self, owner: object) -> None:
        for item in list(self._pending.values()):
            if item.owner is owner and not item.future.done():
                item.future.set_result(types.ElicitResult(action="cancel"))
        self.changed.set()
