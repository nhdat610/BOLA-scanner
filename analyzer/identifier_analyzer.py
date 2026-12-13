"""Recognise object identifiers in URL paths, query strings and JSON bodies.

The rules are application-independent: field names are only hints, and values are also
recognised by their shape (number, UUID, opaque code) and by whether the application
returned them in an identifier-like response field (provenance).
"""

import re
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID

from core.redaction import REDACTED

# Compact (lower-case, no separators) key names that denote an object reference.
# Any key ending in _id, _uuid or _identifier is recognised in addition to these.
IDENTIFIER_KEYS = {
    "id",
    "uuid",
    "identifier",
    "slug",
    "username",
    "account",
    "owner",
    "author",
    "objectid",
    "userid",
    "accountid",
    "ownerid",
    "authorid",
    "profileid",
    "resourceid",
    "recordid",
    "documentid",
    "orderid",
    "projectid",
    "createdby",
    "updatedby",
}

NON_ID_KEYS = {
    "page",
    "pages",
    "p",
    "offset",
    "limit",
    "size",
    "per_page",
    "perpage",
    "count",
    "skip",
    "take",
    "sort",
    "sort_by",
    "sortby",
    "order",
    "order_by",
    "orderby",
    "q",
    "query",
    "search",
    "keyword",
    "lang",
    "locale",
    "format",
    "fields",
}

SIGNAL_WEIGHTS = {
    "uuid": 3,
    "opaque": 2,
    "key_name": 2,
    "provenance": 2,
    "provenance_numeric": 1,
    "numeric": 1,
    "openapi_parameter": 3,
}

_VERSION_SEGMENT = re.compile(r"^v\d+(\.\d+)*$", re.IGNORECASE)
_PATH_SAFE = re.compile(r"[A-Za-z0-9_-]{2,128}")
_OPAQUE = re.compile(r"[A-Za-z0-9_-]{6,128}")

_NON_ID_PREVIOUS = {"page", "pages", "p", "offset", "limit", "size", "step", "v", "version"}

# Generic API path segments that are never object identifiers, even when the same
# text also appears as a value in a response body.
_STATIC_PATH_SEGMENTS = {
    "api",
    "apis",
    "auth",
    "authentication",
    "login",
    "logout",
    "register",
    "admin",
    "health",
    "docs",
    "documentation",
    "swagger",
    "openapi",
}


def normalize_key(key):
    if not isinstance(key, str):
        return ""
    value = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key)
    return value.lower().replace("-", "_")


def is_identifier_key(key):
    normalized = normalize_key(key)
    if not normalized:
        return False
    return (
        normalized.replace("_", "") in IDENTIFIER_KEYS
        or normalized.endswith("_id")
        or normalized.endswith("_uuid")
        or normalized.endswith("_identifier")
    )


def is_non_id_key(key):
    normalized = normalize_key(key)
    if not normalized:
        return False
    return normalized in NON_ID_KEYS or normalized.replace("_", "") in NON_ID_KEYS


def is_identifier_value(value):
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, (int, float)):
        return True
    if not isinstance(value, str):
        return False
    value = value.strip()
    if not value or value == REDACTED:
        return False
    if len(value) > 512:
        return False
    if value.startswith(("http://", "https://", "{", "[")):
        return False
    if "\n" in value or "\r" in value:
        return False
    return True


def is_uuid(value):
    if not isinstance(value, str):
        return False
    try:
        UUID(value)
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def is_opaque_value(value):
    """Return True for a generated-looking code containing letters and digits."""
    return (
        isinstance(value, str)
        and bool(_OPAQUE.fullmatch(value))
        and any(char.isdigit() for char in value)
        and any(char.isalpha() for char in value)
    )


def identifier_score(signals):
    return sum(SIGNAL_WEIGHTS.get(signal, 0) for signal in signals)


def _collect_leaf_values(data, found, depth=0):
    """Collect every scalar identifier-shaped value of a JSON document as a string."""
    if depth > 12:
        return
    if isinstance(data, dict):
        for value in data.values():
            _collect_leaf_values(value, found, depth + 1)
    elif isinstance(data, list):
        for value in data:
            _collect_leaf_values(value, found, depth + 1)
    elif isinstance(data, (int, str)) and not isinstance(data, bool) and is_identifier_value(data):
        text = str(data).strip()
        if text and len(text) <= 128:
            found.add(text)


def _collect_identifier_leaf_values(data, found, depth=0):
    """Collect values only from fields whose names suggest identifiers.

    Used for path templating, so that ordinary response text such as "api" does not
    turn a static URL segment into {id}.
    """
    if depth > 12:
        return
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, (dict, list)):
                _collect_identifier_leaf_values(value, found, depth + 1)
            elif is_identifier_key(key):
                _collect_leaf_values(value, found, depth + 1)
    elif isinstance(data, list):
        for value in data:
            _collect_identifier_leaf_values(value, found, depth + 1)


def _response_bodies(records):
    for record in records or []:
        response = record.get("response")
        if isinstance(response, dict):
            yield response.get("body")


def collect_response_values(records):
    """Return all scalar values in recorded response bodies as strings."""
    found = set()
    for body in _response_bodies(records):
        _collect_leaf_values(body, found)
    return found


def collect_response_identifier_values(records):
    """Return provenance values from identifier-like response fields only."""
    found = set()
    for body in _response_bodies(records):
        _collect_identifier_leaf_values(body, found)
    return found


def path_signals(value, previous_segment=None, known_values=None):
    """Return signals that make a URL path segment a candidate identifier."""
    if not isinstance(value, str) or not value:
        return []
    if value.lower() in _STATIC_PATH_SEGMENTS or _VERSION_SEGMENT.match(value):
        return []
    previous = (previous_segment or "").lower().replace("-", "_")
    signals = []
    if value.isdigit():
        if previous in _NON_ID_PREVIOUS:
            return []
        signals.append("numeric")
    elif is_uuid(value):
        signals.append("uuid")
    elif is_opaque_value(value):
        signals.append("opaque")
    elif not _PATH_SAFE.fullmatch(value):
        return []
    if known_values and value in known_values:
        signals.append("provenance")
    return signals


def value_signals(key, value, location, known_values=None):
    """Return identifier signals for a query, body, or response field."""
    if not is_identifier_value(value):
        return []
    uuid_value = is_uuid(value) if isinstance(value, str) else False
    if is_non_id_key(key) and not uuid_value:
        return []

    signals = []
    if uuid_value:
        signals.append("uuid")
    elif location != "response" and is_opaque_value(
        value.strip() if isinstance(value, str) else None
    ):
        signals.append("opaque")
    if is_identifier_key(key):
        signals.append("key_name")
    if (
        location != "response"
        and known_values
        and not isinstance(value, float)
        and str(value).strip() in known_values
    ):
        numeric = isinstance(value, int) or str(value).strip().isdigit()
        signals.append("provenance_numeric" if numeric else "provenance")
    return signals


def get_endpoint_template(url, known_values=None):
    """Replace dynamic path segments by {id}, leaving static segments unchanged."""
    segments = urlsplit(url).path.split("/")
    normalized = [
        "{id}"
        if path_signals(segment, segments[index - 1] if index else None, known_values)
        else segment
        for index, segment in enumerate(segments)
    ]
    return "/".join(normalized) or "/"


def openapi_endpoint_template(record, fallback):
    """Canonical endpoint from the OpenAPI path and server base path, else `fallback`."""
    openapi_path = record.get("openapi_path")
    if not isinstance(openapi_path, str) or not openapi_path.strip():
        return fallback
    path = "/" + openapi_path.strip().lstrip("/")
    base_path = record.get("openapi_server_base_path") or ""
    base_path = base_path.strip().rstrip("/") if isinstance(base_path, str) else ""
    if not base_path:
        return path
    base_path = "/" + base_path.lstrip("/")
    # Do not duplicate the server prefix when the OpenAPI path already includes it.
    return path if path == base_path or path.startswith(base_path + "/") else base_path + path


def extract_body_identifiers(data, current_path="$", location="body", known_values=None):
    results = []
    if isinstance(data, dict):
        for key, value in data.items():
            field_path = f"{current_path}.{key}"
            signals = value_signals(key, value, location, known_values)
            if signals:
                results.append(
                    {
                        "location": location,
                        "key": key,
                        "field_path": field_path,
                        "value": value,
                        "signals": signals,
                        "score": identifier_score(signals),
                    }
                )
            if isinstance(value, (dict, list)):
                results.extend(extract_body_identifiers(value, field_path, location, known_values))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            results.extend(
                extract_body_identifiers(value, f"{current_path}[{index}]", location, known_values)
            )
    return results


def _schema_property_names(node, names):
    """Collect every property name declared anywhere in a JSON schema."""
    if isinstance(node, dict):
        for name, child in (node.get("properties") or {}).items():
            names.add(name)
            _schema_property_names(child, names)
        for child in node.values():
            _schema_property_names(child, names)
    elif isinstance(node, list):
        for child in node:
            _schema_property_names(child, names)
    return names


def _add_signal(signals, signal):
    if signal not in signals:
        signals.append(signal)


def _path_identifiers(record, path, known_values):
    declared = {
        parameter.get("name")
        for parameter in record.get("openapi_parameters") or []
        if parameter.get("in") == "path"
    }
    base_segments = [
        part for part in (record.get("openapi_server_base_path") or "").split("/") if part
    ]
    template_segments = [part for part in (record.get("openapi_path") or "").split("/") if part]
    segments = path.split("/")
    results = []
    for index, segment in enumerate(segments):
        signals = path_signals(segment, segments[index - 1] if index else None, known_values)
        # path.split('/') starts with an empty item; skip it and the server base path
        # to find the matching OpenAPI template segment.
        template_index = index - len(base_segments) - 1
        if 0 <= template_index < len(template_segments):
            match = re.fullmatch(r"\{([^{}]+)\}", template_segments[template_index])
            if (
                match
                and match.group(1) in declared
                and not is_non_id_key(match.group(1))
                and is_identifier_value(segment)
            ):
                _add_signal(signals, "openapi_parameter")
        if signals:
            results.append(
                {
                    "location": "path",
                    "key": "path_segment",
                    "value": segment,
                    "segment_index": index,
                    "signals": signals,
                    "score": identifier_score(signals),
                }
            )
    return results


def _query_identifiers(record, query, known_values):
    declared = {
        parameter.get("name")
        for parameter in record.get("openapi_parameters") or []
        if parameter.get("in") == "query"
    }
    items = record.get("query_params") or [
        {"name": key, "value": value} for key, value in parse_qsl(query, keep_blank_values=True)
    ]
    results = []
    for parameter in items:
        key, value = parameter.get("name"), parameter.get("value")
        signals = value_signals(key, value, "query", known_values)
        if key in declared and not is_non_id_key(key) and is_identifier_value(value):
            _add_signal(signals, "openapi_parameter")
        if signals:
            results.append(
                {
                    "location": "query",
                    "key": key,
                    "value": value,
                    "signals": signals,
                    "score": identifier_score(signals),
                }
            )
    return results


def _body_identifiers(record, known_values):
    items = extract_body_identifiers(
        record.get("request_body"), location="body", known_values=known_values
    )
    declared = _schema_property_names(record.get("openapi_request_body") or {}, set())
    for item in items:
        if item["key"] in declared and not is_non_id_key(item["key"]):
            _add_signal(item["signals"], "openapi_parameter")
            item["score"] = identifier_score(item["signals"])
    return items


def analyze_request(record, account, known_values=None, path_known_values=None):
    """Find identifier candidates in one recorded request/response.

    `known_values` (every response value) feeds provenance for query and body fields.
    `path_known_values` (identifier-like fields only) feeds path templating; when omitted
    `known_values` is used for both.
    """
    url = record.get("url", "")
    parts = urlsplit(url)
    path_values = path_known_values if path_known_values is not None else known_values
    endpoint = openapi_endpoint_template(record, get_endpoint_template(url, path_values))
    method = str(record.get("method", "")).upper()

    results = _path_identifiers(record, parts.path, path_values)
    results += _query_identifiers(record, parts.query, known_values)
    results += _body_identifiers(record, known_values)

    response = record.get("response") or {}
    for item in extract_body_identifiers(response.get("body"), location="response"):
        item["response_status"] = response.get("status")
        results.append(item)

    for item in results:
        item.update({"account": account, "method": method, "url": url, "endpoint": endpoint})
    return results
