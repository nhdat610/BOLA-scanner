"""OpenAPI 3.x and Swagger 2.0 parsing, reference resolution and retrieval."""

import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import yaml

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
CONVENTIONAL_SPEC_PATHS = (
    "/openapi.json",
    "/openapi.yaml",
    "/swagger.json",
    "/v3/api-docs",
    "/api-docs",
)


def _resolve_ref(document, value, seen=frozenset()):
    """Recursively resolve local JSON Pointer references."""
    if isinstance(value, list):
        return [_resolve_ref(document, item, seen) for item in value]
    if not isinstance(value, dict):
        return value
    if "$ref" not in value:
        return {key: _resolve_ref(document, child, seen) for key, child in value.items()}
    ref = value["$ref"]
    siblings = {key: child for key, child in value.items() if key != "$ref"}
    if not isinstance(ref, str) or not ref.startswith("#/") or ref in seen:
        return {key: _resolve_ref(document, child, seen) for key, child in siblings.items()}
    target = document
    try:
        for part in ref[2:].split("/"):
            target = target[part.replace("~1", "/").replace("~0", "~")]
    except (KeyError, TypeError):
        return value
    resolved = _resolve_ref(document, target, seen | {ref})
    if isinstance(resolved, dict):
        resolved.update(_resolve_ref(document, siblings, seen | {ref}))
    return resolved


def _root_servers(document):
    """Server list of the document; Swagger 2.0 host/basePath become one server."""
    if document.get("swagger"):
        host, base = document.get("host") or "", document.get("basePath") or ""
        if not host and not base:
            return []
        scheme = (document.get("schemes") or ["https"])[0]
        return [{"url": f"{scheme}://{host}{base}" if host else base}]
    return document.get("servers") or []


def _parameters(document, parameters):
    result = {}
    for parameter in parameters:
        if isinstance(parameter, dict) and parameter.get("name"):
            result[(parameter.get("in"), parameter["name"])] = {
                "name": parameter["name"],
                "in": parameter.get("in"),
                "required": bool(parameter.get("required", False)),
                "schema": _resolve_ref(document, parameter.get("schema", {})),
                "description": parameter.get("description"),
            }
    return list(result.values())


def _request_body(document, operation, parameters):
    """JSON request schema: OpenAPI 3 requestBody or Swagger 2 `in: body` parameter."""
    schema = None
    body = _resolve_ref(document, operation.get("requestBody"))
    if isinstance(body, dict):
        for content_type, media in (body.get("content") or {}).items():
            if "json" in content_type.lower() and isinstance(media, dict):
                schema = _resolve_ref(document, media.get("schema"))
                break
    for parameter in parameters:
        if isinstance(parameter, dict) and parameter.get("in") == "body":
            schema = _resolve_ref(document, parameter.get("schema"))
    return schema


def parse_openapi_text(content):
    try:
        document = yaml.safe_load(content)
    except yaml.YAMLError as error:
        raise ValueError("Cannot read OpenAPI specification") from error
    return parse_openapi_document(document)


def parse_openapi_file(file_path):
    return parse_openapi_text(Path(file_path).read_text(encoding="utf-8"))


def parse_openapi_document(document):
    """Reduce a specification to its endpoints, parameters, request bodies and server paths."""
    if not isinstance(document, dict):
        raise ValueError("Invalid OpenAPI document")
    version = document.get("openapi") or document.get("swagger")
    if not version:
        raise ValueError("OpenAPI/Swagger version not found")
    paths = document.get("paths", {})
    if not isinstance(paths, dict):
        raise ValueError("Invalid OpenAPI paths")

    root_servers = _root_servers(document)
    endpoints = []
    for path, raw_path_item in paths.items():
        path_item = _resolve_ref(document, raw_path_item)
        if not isinstance(path_item, dict):
            continue
        common = path_item.get("parameters") or []
        for method, raw_operation in path_item.items():
            if method.lower() not in HTTP_METHODS:
                continue
            operation = _resolve_ref(document, raw_operation)
            if not isinstance(operation, dict):
                continue
            parameters = _resolve_ref(document, common + (operation.get("parameters") or []))
            responses = operation.get("responses") or {}
            servers = operation.get("servers") or path_item.get("servers") or root_servers
            endpoints.append(
                {
                    "method": method.upper(),
                    "path": path,
                    "operation_id": operation.get("operationId"),
                    "parameters": _parameters(document, parameters),
                    "request_body": _request_body(document, operation, parameters),
                    "responses": list(responses) if isinstance(responses, dict) else [],
                    "servers": servers,
                    "server_base_paths": [
                        urlsplit(server["url"]).path.rstrip("/")
                        for server in servers
                        if isinstance(server, dict) and server.get("url")
                    ],
                }
            )
    info = document.get("info") or {}
    return {
        "version": version,
        "title": info.get("title"),
        "servers": root_servers,
        "endpoints": endpoints,
    }


def find_spec_in_records(records):
    """Return the first specification found among captured JSON responses, or None."""
    for record in records:
        body = (record.get("response") or {}).get("body")
        if (
            isinstance(body, dict)
            and (body.get("openapi") or body.get("swagger"))
            and isinstance(body.get("paths"), dict)
        ):
            return parse_openapi_document(body)
    return None


async def fetch_openapi(url, scope):
    if not scope.allows(url):
        raise ValueError("OpenAPI URL is outside the allowed scope")
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        response = await client.get(
            url, headers={"Accept": "application/json, application/yaml, text/yaml"}
        )
        response.raise_for_status()
        return parse_openapi_text(response.text)


async def discover_openapi(scope):
    """Try conventional specification paths on the target origin."""
    target = urlsplit(scope.target_url)
    async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
        for path in CONVENTIONAL_SPEC_PATHS:
            url = f"{target.scheme}://{target.netloc}{path}"
            if not scope.allows(url):
                continue
            try:
                response = await client.get(
                    url, headers={"Accept": "application/json, application/yaml"}
                )
                if response.status_code == 200:
                    parsed = parse_openapi_text(response.text)
                    parsed["source_url"] = url
                    return parsed
            except (httpx.HTTPError, ValueError):
                continue
    return None


def _path_patterns(endpoint):
    """Regexes matching real URL paths of one endpoint, one per server base path."""
    template = endpoint.get("path", "").lstrip("/")
    return [
        (
            prefix,
            re.compile(
                "^" + re.sub(r"\{[^/{}]+\}", "[^/]+", f"{prefix}/{template}".rstrip("/")) + "/?$"
            ),
        )
        for prefix in endpoint.get("server_base_paths") or [""]
    ]


def enrich_records_with_openapi(records, specification):
    """Attach the matching declared parameters to each captured request."""
    if not specification:
        return records
    compiled = [
        (endpoint, _path_patterns(endpoint)) for endpoint in specification.get("endpoints", [])
    ]
    for record in records:
        path = urlsplit(record.get("url", "")).path or "/"
        method = str(record.get("method", "GET")).upper()
        for endpoint, patterns in compiled:
            if endpoint.get("method") != method:
                continue
            prefix = next((prefix for prefix, pattern in patterns if pattern.match(path)), None)
            if prefix is None:
                continue
            record["openapi_path"] = endpoint.get("path", "")
            record["openapi_server_base_path"] = prefix
            record["openapi_parameters"] = endpoint.get("parameters", [])
            record["openapi_request_body"] = endpoint.get("request_body")
            break
    return records
