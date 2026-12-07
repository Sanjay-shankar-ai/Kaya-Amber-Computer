"""Lightweight pure-Starlette + Pydantic router facade (zero FastAPI dependency)."""
from __future__ import annotations

import functools
import inspect
import json
from dataclasses import dataclass
from typing import Any, Callable, Literal, Optional, Union, get_args, get_origin, get_type_hints

import anyio
from pydantic import BaseModel, ValidationError
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

__all__ = [
    "APIRouter",
    "File",
    "FileResponse",
    "Form",
    "HTTPException",
    "Header",
    "JSONResponse",
    "Query",
    "Response",
    "StreamingResponse",
    "UploadFile",
]

UploadFile = StarletteUploadFile
_UNSET = object()


class HTTPException(Exception):
    """HTTP error raised by route handlers and rendered as JSONResponse({detail})."""

    def __init__(self, status_code: int, detail: Any = None, headers: Optional[dict[str, str]] = None) -> None:
        super().__init__(str(detail or f"HTTP {status_code}"))
        self.status_code = int(status_code)
        self.detail = detail
        self.headers = headers


@dataclass
class _ParamSpec:
    kind: Literal["query", "header", "form", "file"]
    default: Any = _UNSET
    ge: Optional[float] = None
    le: Optional[float] = None
    min_length: Optional[int] = None
    description: str = ""


def Query(
    default: Any = _UNSET,
    *,
    ge: Optional[float] = None,
    le: Optional[float] = None,
    min_length: Optional[int] = None,
    description: str = "",
) -> Any:
    return _ParamSpec("query", default=default, ge=ge, le=le, min_length=min_length, description=description)


def Header(default: Any = _UNSET, *, description: str = "") -> Any:
    return _ParamSpec("header", default=default, description=description)


def Form(default: Any = _UNSET, *, description: str = "") -> Any:
    return _ParamSpec("form", default=default, description=description)


def File(default: Any = _UNSET, *, description: str = "") -> Any:
    return _ParamSpec("file", default=default, description=description)


def _unwrap_optional(annotation: Any) -> tuple[Any, bool]:
    if annotation is inspect.Parameter.empty or annotation is None:
        return Any, True
    origin = get_origin(annotation)
    if origin is Union:
        args = [a for a in get_args(annotation) if a is not type(None)]
        if len(args) == 1:
            return args[0], True
    return annotation, False


def _is_pydantic_model(annotation: Any) -> bool:
    base, _ = _unwrap_optional(annotation)
    return isinstance(base, type) and issubclass(base, BaseModel)


def _coerce_scalar(raw: Any, annotation: Any, *, field_name: str, spec: Optional[_ParamSpec]) -> Any:
    base, is_opt = _unwrap_optional(annotation)
    if raw is None or (raw == "" and is_opt and base is not str):
        return None
    val: Any = raw
    origin = get_origin(base)
    if origin is Literal:
        choices = get_args(base)
        if raw not in choices:
            raise HTTPException(
                status_code=422,
                detail=[{"loc": ["query", field_name], "msg": f"Expected one of {list(choices)}", "input": raw}],
            )
        val = raw
    elif base is bool:
        if isinstance(raw, bool):
            val = raw
        else:
            s = str(raw).strip().lower()
            if s in ("1", "true", "yes", "on"):
                val = True
            elif s in ("0", "false", "no", "off"):
                val = False
            else:
                raise HTTPException(status_code=422, detail=f"Invalid boolean for '{field_name}': {raw}")
    elif base is int:
        try:
            val = int(raw)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail=f"Invalid integer for '{field_name}': {raw}")
    elif base is float:
        try:
            val = float(raw)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail=f"Invalid float for '{field_name}': {raw}")
    else:
        val = str(raw)

    if spec is not None:
        if spec.ge is not None and isinstance(val, (int, float)) and val < spec.ge:
            raise HTTPException(status_code=422, detail=f"'{field_name}' must be >= {spec.ge}")
        if spec.le is not None and isinstance(val, (int, float)) and val > spec.le:
            raise HTTPException(status_code=422, detail=f"'{field_name}' must be <= {spec.le}")
        if spec.min_length is not None and isinstance(val, str) and len(val) < spec.min_length:
            raise HTTPException(status_code=422, detail=f"'{field_name}' min length is {spec.min_length}")
    return val


def _wrap_endpoint(fn: Callable[..., Any]) -> Callable[[Request], Any]:
    sig = inspect.signature(fn)
    try:
        hints = get_type_hints(fn)
    except Exception:
        hints = {}
    is_async = inspect.iscoroutinefunction(fn)

    async def _starlette_endpoint(request: Request) -> Response:
        kwargs: dict[str, Any] = {}
        form_data: Any = None
        json_loaded = False
        json_body: Any = None
        try:
            for name, param in sig.parameters.items():
                ann = hints.get(name, param.annotation)
                default = param.default
                spec = default if isinstance(default, _ParamSpec) else None

                # 1. Path parameters take priority
                if name in request.path_params:
                    kwargs[name] = _coerce_scalar(request.path_params[name], ann, field_name=name, spec=spec)
                    continue

                # 2. Request object injection if requested
                if ann is Request:
                    kwargs[name] = request
                    continue

                # 3. Pydantic request body model
                if _is_pydantic_model(ann) and spec is None:
                    model_cls, is_opt = _unwrap_optional(ann)
                    if not json_loaded:
                        raw_bytes = await request.body()
                        json_loaded = True
                        if raw_bytes:
                            try:
                                json_body = json.loads(raw_bytes.decode("utf-8"))
                            except Exception as exc:
                                raise HTTPException(status_code=422, detail=f"Invalid JSON body: {exc}")
                    if json_body is None:
                        if is_opt or default is not inspect.Parameter.empty:
                            kwargs[name] = None if default is inspect.Parameter.empty else default
                            continue
                        raise HTTPException(status_code=422, detail=f"Missing JSON body for '{name}'")
                    try:
                        kwargs[name] = model_cls.model_validate(json_body)
                    except ValidationError as exc:
                        return JSONResponse({"detail": exc.errors()}, status_code=422)
                    continue

                # 4. Header parameter
                if spec is not None and spec.kind == "header":
                    hdr_name = name.replace("_", "-")
                    raw_hdr = request.headers.get(hdr_name)
                    if raw_hdr is None:
                        if spec.default is not _UNSET and spec.default is not ...:
                            kwargs[name] = spec.default
                        else:
                            raise HTTPException(status_code=422, detail=f"Missing header '{hdr_name}'")
                    else:
                        kwargs[name] = _coerce_scalar(raw_hdr, ann, field_name=name, spec=spec)
                    continue

                # 5. Multipart Form / UploadFile parameter
                if spec is not None and spec.kind in ("file", "form"):
                    if form_data is None:
                        form_data = await request.form()
                    if spec.kind == "file":
                        f_item = form_data.get(name)
                        if f_item is None:
                            if spec.default is not _UNSET and spec.default is not ...:
                                kwargs[name] = spec.default
                            else:
                                raise HTTPException(status_code=422, detail=f"Missing uploaded file '{name}'")
                        else:
                            kwargs[name] = f_item
                    else:
                        if name in form_data:
                            kwargs[name] = _coerce_scalar(form_data.get(name), ann, field_name=name, spec=spec)
                        elif spec.default is not _UNSET and spec.default is not ...:
                            kwargs[name] = spec.default
                        else:
                            raise HTTPException(status_code=422, detail=f"Missing form field '{name}'")
                    continue

                # 6. Query parameter (explicit Query(...) or scalar default)
                raw_q = request.query_params.get(name)
                if raw_q is not None:
                    kwargs[name] = _coerce_scalar(raw_q, ann, field_name=name, spec=spec)
                elif spec is not None:
                    if spec.default is not _UNSET and spec.default is not ...:
                        kwargs[name] = spec.default
                    else:
                        raise HTTPException(status_code=422, detail=f"Missing required query parameter '{name}'")
                elif default is not inspect.Parameter.empty:
                    kwargs[name] = default
                else:
                    raise HTTPException(status_code=422, detail=f"Missing required parameter '{name}'")

            if is_async:
                result = await fn(**kwargs)
            else:
                result = await anyio.to_thread.run_sync(functools.partial(fn, **kwargs))

            if isinstance(result, Response):
                return result
            if isinstance(result, BaseModel):
                return JSONResponse(result.model_dump())
            return JSONResponse(result)
        except HTTPException as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    return _starlette_endpoint


class APIRouter:
    """Minimal drop-in pure-Starlette router supporting .get/.post/.patch/.delete/.routes."""

    def __init__(self, *, prefix: str = "", tags: Optional[list[str]] = None) -> None:
        self.prefix = prefix.rstrip("/")
        self.tags = tags or []
        self.routes: list[Route] = []

    def add_api_route(self, path: str, endpoint: Callable[..., Any], *, methods: list[str]) -> None:
        full_path = f"{self.prefix}{path}" if self.prefix else path
        wrapped = _wrap_endpoint(endpoint)
        self.routes.append(Route(full_path, endpoint=wrapped, methods=methods, name=endpoint.__name__))

    def _decorator(self, path: str, methods: list[str]) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def _reg(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.add_api_route(path, fn, methods=methods)
            return fn

        return _reg

    def get(self, path: str, **_kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return self._decorator(path, ["GET"])

    def post(self, path: str, **_kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return self._decorator(path, ["POST"])

    def patch(self, path: str, **_kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return self._decorator(path, ["PATCH"])

    def delete(self, path: str, **_kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return self._decorator(path, ["DELETE"])
