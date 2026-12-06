import re
from urllib.parse import urlsplit, parse_qsl
from uuid import UUID


# Field names that commonly identify an object or its owner. Keep this list
# explicit: fields such as "tag", "title" or arbitrary strings are not IDs.
IDENTIFIER_KEYS = {
    "id", "uuid", "identifier", "objectid", "object_id",
    "slug", "username", "userid", "user_id", "useruuid",
    "account", "accountid", "account_id", "owner", "ownerid",
    "owner_id", "author", "authorid", "author_id", "profileid",
    "profile_id", "resourceid", "resource_id", "recordid",
    "record_id", "orderid", "order_id", "projectid", "project_id",
    "documentid", "document_id", "commentid", "comment_id",
    "postid", "post_id", "articleid", "article_id",
    "createdby", "created_by", "updatedby", "updated_by",
}

# Resource names used to infer a path parameter. This is a heuristic, not
# proof that the segment is an authorization-sensitive object identifier.
RESOURCE_SEGMENTS = {
    "user", "users", "profile", "profiles", "account", "accounts",
    "order", "orders", "product", "products", "item", "items",
    "article", "articles", "post", "posts", "comment", "comments",
    "project", "projects", "document", "documents", "file", "files",
    "invoice", "invoices", "payment", "payments", "ticket", "tickets",
    "message", "messages", "task", "tasks", "team", "teams",
    "organization", "organizations", "customer", "customers",
    "address", "addresses", "cart", "carts",
}

RESERVED_PATH_SEGMENTS = {
    "api", "v1", "v2", "v3", "login", "logout", "register",
    "signup", "signin", "refresh", "token", "feed", "favorite",
    "favorites", "follow", "followers", "following", "comments",
    "tags", "search", "health", "status", "docs", "openapi",
    "swagger", "graphql", "me", "current", "new", "create",
}


def _normalize_key(key):
    if not isinstance(key, str):
        return ""
    value = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key)
    return value.lower().replace("-", "_")


def is_identifier_key(key):
    normalized = _normalize_key(key)
    if not normalized:
        return False
    compact = normalized.replace("_", "")
    return (
        normalized in IDENTIFIER_KEYS
        or compact in IDENTIFIER_KEYS
        or normalized.endswith("_id")
        or normalized.endswith("_uuid")
        or normalized.endswith("_identifier")
    )


def is_identifier_value(value):
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, (int, float)):
        return True
    if not isinstance(value, str):
        return False
    value = value.strip()
    if not value or value == "[REDACTED]":
        return False
    if len(value) > 512:
        return False
    # Do not treat serialized objects, URLs, or free-form multi-line text as IDs.
    if value.startswith(("http://", "https://", "{" , "[")):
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


_VERSION_SEGMENT = re.compile(r"^v\d+(\.\d+)*$", re.IGNORECASE)

# A number after these segments is a counter, not an object identifier.
_NON_ID_PREVIOUS = {
    "page", "pages", "p", "offset", "limit", "size", "step", "v", "version",
}


def is_path_identifier(value, previous_segment=None):
    """Recognize numeric/UUID/opaque IDs and plausible values after resources."""
    if not isinstance(value, str) or not value:
        return False
    previous = (previous_segment or "").lower().replace("-", "_")
    if _VERSION_SEGMENT.match(value):
        return False
    if value.isdigit():
        return previous not in _NON_ID_PREVIOUS
    if is_uuid(value):
        return True
    candidate = value.lower()
    if candidate in RESERVED_PATH_SEGMENTS:
        return False
    # Slugs/usernames/codes are single path-safe segments. File names and
    # static assets contain a dot and are rejected here.
    if not re.fullmatch(r"[A-Za-z0-9_-]{2,128}", value):
        return False
    if previous in RESOURCE_SEGMENTS or previous.endswith("s"):
        return True
    # Opaque identifiers (ObjectId, vehicle/ticket codes, base62 ...) after a
    # singular or unknown parent: require letters AND digits to avoid words.
    return (
        len(value) >= 6
        and any(char.isdigit() for char in value)
        and any(char.isalpha() for char in value)
    )


def get_endpoint_template(url):
    parts = urlsplit(url)
    segments = parts.path.split("/")
    normalized = []
    for index, segment in enumerate(segments):
        previous = segments[index - 1] if index > 0 else None
        if is_path_identifier(segment, previous):
            normalized.append("{id}")
        else:
            normalized.append(segment)
    return "/".join(normalized) or "/"


def extract_body_identifiers(data, current_path="$", location="body"):
    results = []
    if isinstance(data, dict):
        for key, value in data.items():
            field_path = f"{current_path}.{key}"
            if is_identifier_key(key) and is_identifier_value(value):
                results.append({
                    "location": location,
                    "key": key,
                    "field_path": field_path,
                    "value": value,
                })
            if isinstance(value, (dict, list)):
                results.extend(extract_body_identifiers(value, field_path, location))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            results.extend(extract_body_identifiers(
                value, f"{current_path}[{index}]", location
            ))
    return results


def analyze_request(record, account):
    url = record.get("url", "")
    parts = urlsplit(url)
    endpoint = get_endpoint_template(url)
    method = str(record.get("method", "")).upper()
    results = []

    segments = parts.path.split("/")
    for index, segment in enumerate(segments):
        previous = segments[index - 1] if index > 0 else None
        if is_path_identifier(segment, previous):
            results.append({
                "location": "path",
                "key": "path_segment",
                "value": segment,
                "segment_index": index,
            })

    # Prefer the collector's parsed query list, but support records that only
    # contain a URL. This keeps the analyzer usable with imported traffic too.
    query_items = record.get("query_params") or [
        {"name": key, "value": value}
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
    ]
    for parameter in query_items:
        key = parameter.get("name")
        value = parameter.get("value")
        if (
            (is_identifier_key(key) or is_uuid(value))
            and is_identifier_value(value)
        ):
            results.append({"location": "query", "key": key, "value": value})

    results.extend(extract_body_identifiers(record.get("request_body"), location="body"))

    response = record.get("response") or {}
    response_items = extract_body_identifiers(
        response.get("body"), location="response"
    )
    for item in response_items:
        item["response_status"] = response.get("status")
    results.extend(response_items)

    for item in results:
        item.update({
            "account": account,
            "method": method,
            "url": url,
            "endpoint": endpoint,
        })
    return results


def analyze_requests(records, account):
    identifiers = []
    seen = set()
    for record in records:
        for item in analyze_request(record, account):
            key = (
                item["account"], item["method"], item["endpoint"],
                item["location"], item["key"], item.get("field_path"),
                str(item["value"]),
            )
            if key not in seen:
                seen.add(key)
                identifiers.append(item)
    return identifiers
