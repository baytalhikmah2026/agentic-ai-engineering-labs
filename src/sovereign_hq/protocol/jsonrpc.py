"""JSON-RPC 2.0: requests, responses, standard error codes, batches and notifications."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

# Error codes defined by the JSON-RPC 2.0 specification.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

# Codes -32000 to -32099 are reserved for server errors; Sovereign HQ defines its own here.
AGENT_STOPPED = -32000
STEP_LIMIT = -32001
LOOP_DETECTED = -32002
BUDGET_EXCEEDED = -32003
NOT_FOUND = -32004
INVALID_STATE = -32005


class RpcError(Exception):
    """An error that becomes a JSON-RPC error object."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class Request(BaseModel):
    """One JSON-RPC 2.0 request. Without an "id" member it is a notification."""

    model_config = ConfigDict(extra="forbid")

    jsonrpc: Literal["2.0"]
    method: str = Field(min_length=1)
    params: dict[str, Any] | list[Any] | None = None
    id: str | int | None = None

    @property
    def is_notification(self) -> bool:
        return "id" not in self.model_fields_set


def error_response(request_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "error": error, "id": request_id}


@dataclass(frozen=True)
class Method:
    params: type[BaseModel]
    func: Callable[[Any], Any]


class Dispatcher:
    """Routes JSON-RPC requests to registered Python functions."""

    def __init__(self) -> None:
        self.methods: dict[str, Method] = {}

    def register(self, name: str, params: type[BaseModel], func: Callable[[Any], Any]) -> None:
        self.methods[name] = Method(params, func)

    def handle_text(self, raw: str | bytes) -> dict[str, Any] | list[dict[str, Any]] | None:
        """Handle the raw body of an HTTP request; None means "send no response"."""
        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return error_response(None, PARSE_ERROR, "Parse error")
        return self.handle(payload)

    def handle(self, payload: Any) -> dict[str, Any] | list[dict[str, Any]] | None:
        if isinstance(payload, list):
            if not payload:
                return error_response(None, INVALID_REQUEST, "Invalid Request")
            responses = [self.handle_one(item) for item in payload]
            answered = [response for response in responses if response is not None]
            return answered or None
        return self.handle_one(payload)

    def handle_one(self, item: Any) -> dict[str, Any] | None:
        try:
            request = Request.model_validate(item)
        except ValidationError:
            return error_response(None, INVALID_REQUEST, "Invalid Request")
        response = self.call(request)
        return None if request.is_notification else response

    def call(self, request: Request) -> dict[str, Any]:
        method = self.methods.get(request.method)
        if method is None:
            return error_response(request.id, METHOD_NOT_FOUND, "Method not found")
        if isinstance(request.params, list):
            return error_response(request.id, INVALID_PARAMS, "Invalid params: use named params")
        try:
            params = method.params.model_validate(request.params or {})
        except ValidationError as error:
            details = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()]
            return error_response(request.id, INVALID_PARAMS, "Invalid params", details)
        try:
            result = method.func(params)
        except RpcError as error:
            return error_response(request.id, error.code, error.message, error.data)
        except Exception:
            return error_response(request.id, INTERNAL_ERROR, "Internal error")
        return {"jsonrpc": "2.0", "result": result, "id": request.id}
