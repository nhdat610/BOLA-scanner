"""Request OpenAPI GET endpoints the browser never called, using ids the application returned.

For an endpoint such as GET /invoices/{invoiceId}, the ids come from the account's own
response to the collection endpoint GET /invoices. Each account probes only ids it received,
so the result looks like traffic captured from that account and feeds the normal test case
generator.
"""

import asyncio
import logging
import re
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit

import httpx

from analyzer.case_generator import is_usable_record
from analyzer.identifier_analyzer import is_identifier_value, normalize_key
from auth.auth_manager import build_headers
from collector.normalizer import normalize_record
from collector.openapi_parser import enrich_records_with_openapi
from core.config import section
from executor.runner import ACCEPT, send_request, validate_test_case

logger = logging.getLogger(__name__)

_PATH_PARAMETER = re.compile(r"\{([^{}]+)\}")


def _collection_and_parameter(path):
    """Map a single-parameter resource path to its collection and parameter name."""
    names = _PATH_PARAMETER.findall(path)
    prefix = path.split("{", 1)[0]
    if len(names) != 1 or not prefix.endswith("/") or prefix == "/":
        return None
    return prefix.rstrip("/"), names[0]


def _items(body):
    """Extract collection objects from common JSON response envelopes."""
    if isinstance(body, list):
        return [item for item in body if isinstance(item, dict)]
    if not isinstance(body, dict):
        return []

    # Prefer conventional collection fields. A response can also contain other
    # arrays (for example invoice lines), which must not be mistaken for items.
    for key in ("data", "items", "results", "records"):
        value = body.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


def _candidate(item, parameter):
    """Resolve an OpenAPI path parameter against a collection object's fields."""
    wanted = normalize_key(parameter)
    value = next(
        (candidate for key, candidate in item.items() if normalize_key(key) == wanted),
        None,
    )
    if value is None and wanted.endswith("id"):
        value = next(
            (candidate for key, candidate in item.items() if normalize_key(key) == "id"),
            None,
        )
    return value if is_identifier_value(value) else None


def _collection_values(records, collection):
    """Ids from successful GET responses of the collection endpoint, without duplicates."""
    values = []
    for record in records:
        response = record.get("response") or {}
        status = response.get("status")
        if (
            record.get("method") == "GET"
            and record.get("openapi_path") == collection
            and status is not None
            and 200 <= int(status) < 300
        ):
            values.extend(_items(response.get("body")))
    return values


def _server_url(endpoint, target_url):
    servers = endpoint.get("servers") or []
    base = servers[0].get("url", "") if servers and isinstance(servers[0], dict) else ""
    if "{" in base:
        return None  # server variables are not resolved
    if not urlsplit(base).scheme:
        target = urlsplit(target_url)
        base = f"{target.scheme}://{target.netloc}{base}"
    return base.rstrip("/")


def _plan(spec, account_records, limit):
    """List (account, endpoint, parameter, value) probes, `limit` per account and endpoint."""
    # An endpoint counts as already requested only if the browser record can seed a test.
    # A PDF/binary XHR is stored without body or hash and is unusable, so such endpoints
    # (for example GET /invoices/{n}/download-pdf) must still be probed.
    requested = {
        (account, record.get("method"), record.get("openapi_path"))
        for account, records in account_records.items()
        for record in records
        if is_usable_record(record)
    }
    plan = []
    for endpoint in spec.get("endpoints", []):
        parsed = _collection_and_parameter(endpoint.get("path", ""))
        if endpoint.get("method") != "GET" or parsed is None:
            continue
        collection, parameter = parsed
        per_account = {
            account: [
                value
                for item in _collection_values(records, collection)
                if (value := _candidate(item, parameter)) is not None
            ]
            for account, records in account_records.items()
        }
        # An id returned to several accounts belongs to a shared catalogue, not to one owner.
        holders = {}
        for account, values in per_account.items():
            for value in set(map(str, values)):
                holders.setdefault(value, set()).add(account)
        for account, values in per_account.items():
            if (account, "GET", endpoint["path"]) in requested:
                continue
            own = list(dict.fromkeys(str(v) for v in values if len(holders[str(v)]) == 1))
            plan += [(account, endpoint, parameter, value) for value in own[:limit]]
    return plan


async def probe_openapi_endpoints(spec, account_records, config, sessions):
    """Probe eligible GET endpoints using identifiers returned to each account.

    Successful JSON and non-JSON responses are recorded. Only JSON object
    responses can provide structured object evidence to the case generator.
    """
    execution = section(config, "execution")
    if not spec or not execution["enabled"]:
        return []
    plan = _plan(spec, account_records, section(config, "generation")["max_per_group"])
    timeout_s = max(1, execution["timeout_ms"]) / 1000
    delay_s = max(0, execution["delay_ms"]) / 1000
    added = []

    async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=False) as client:
        for index, (account, endpoint, parameter, value) in enumerate(plan):
            base = _server_url(endpoint, config["target_url"])
            if base is None:
                continue
            path = endpoint["path"].replace("{" + parameter + "}", quote(str(value), safe=""))
            url = base + path
            if not validate_test_case({"method": "GET", "request": {"url": url}}, config)[0]:
                continue
            session = sessions.get(account) or {}
            headers = build_headers(
                config.get("auth"),
                account,
                url,
                session.get("cookies", []),
                session.get("captured_headers", {}),
            )
            headers.setdefault("Accept", ACCEPT)
            if index and delay_s:
                await asyncio.sleep(delay_s)
            response, _ = await send_request(
                client, "GET", {"url": url}, headers, timeout_s, execution["max_response_body"]
            )
            status = response["status"]
            if status is None or not 200 <= status < 300:
                continue
            # Keep successful non-JSON responses (for example PDF downloads) in
            # traffic so the endpoint is recorded as discovered. The case
            # generator still requires usable object evidence before creating a test.
            record = normalize_record(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "method": "GET",
                    "url": url,
                    "resource_type": "openapi_probe",
                    "source_page": None,
                    "request_headers": {},
                    "request_body": None,
                    "response": response,
                    "error": None,
                }
            )
            record.update(occurrences=1, account=account)
            account_records[account].append(record)
            added.append(record)

    enrich_records_with_openapi(added, spec)
    logger.info(
        "OpenAPI probes: %d of %d planned requests returned a successful response",
        len(added),
        len(plan),
    )
    return added
