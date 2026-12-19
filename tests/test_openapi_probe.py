import asyncio

from analyzer.case_generator import generate_test_cases
from collector import openapi_probe
from collector.openapi_parser import enrich_records_with_openapi, parse_openapi_document

SPEC = parse_openapi_document(
    {
        "openapi": "3.0.0",
        "servers": [{"url": "https://api.example.test"}],
        "paths": {
            "/items": {"get": {"responses": {"200": {}}}},
            "/items/{itemId}": {
                "get": {
                    "parameters": [{"name": "itemId", "in": "path", "required": True}],
                    "responses": {"200": {}},
                }
            },
            "/orders/{order_number}/pdf": {
                "get": {
                    "parameters": [{"name": "order_number", "in": "path", "required": True}],
                    "responses": {"200": {}},
                }
            },
            "/orders": {"get": {"responses": {"200": {}}}},
            "/catalog": {"get": {"responses": {"200": {}}}},
            "/catalog/{id}": {
                "get": {
                    "parameters": [{"name": "id", "in": "path", "required": True}],
                    "responses": {"200": {}},
                }
            },
        },
    }
)

CONFIG = {
    "target_url": "https://shop.example.test",
    "allowed_hosts": ["shop.example.test", "api.example.test"],
    "auth": {"accounts": {"a": {}, "b": {}}},
    "execution": {"delay_ms": 0},
}


def _listing(url, body):
    return {
        "method": "GET",
        "url": url,
        "request_body": None,
        "response": {"status": 200, "headers": {}, "body": body},
    }


def _records():
    records = {
        "a": [
            _listing("https://api.example.test/items", [{"id": "ITEM-A1", "name": "x"}]),
            _listing("https://api.example.test/orders", {"data": [{"order_number": "ORD-A1"}]}),
            _listing("https://api.example.test/catalog", [{"id": "CAT-1"}, {"id": "CAT-2"}]),
        ],
        "b": [
            _listing("https://api.example.test/items", [{"id": "ITEM-B1", "name": "y"}]),
            _listing("https://api.example.test/orders", {"data": [{"order_number": "ORD-B1"}]}),
            _listing("https://api.example.test/catalog", [{"id": "CAT-1"}, {"id": "CAT-2"}]),
        ],
    }
    for items in records.values():
        enrich_records_with_openapi(items, SPEC)
    return records


def _probe(monkeypatch, records, status=200):
    sent = []

    async def fake_send(client, method, request, headers, timeout_s, max_body):
        sent.append(request["url"])
        return {"status": status, "headers": {}, "body": {"id": request["url"]}, "error": None}, 1.0

    monkeypatch.setattr(openapi_probe, "send_request", fake_send)
    asyncio.run(openapi_probe.probe_openapi_endpoints(SPEC, records, CONFIG, {}))
    return sent


def test_probe_uses_each_accounts_own_ids_and_skips_shared_catalogue(monkeypatch):
    sent = _probe(monkeypatch, _records())

    assert sorted(sent) == [
        "https://api.example.test/items/ITEM-A1",
        "https://api.example.test/items/ITEM-B1",
        "https://api.example.test/orders/ORD-A1/pdf",
        "https://api.example.test/orders/ORD-B1/pdf",
    ]


def test_probe_records_feed_cross_account_test_cases(monkeypatch):
    records = _records()
    _probe(monkeypatch, records)

    cases = generate_test_cases(records)["test_cases"]
    tested = {(case["endpoint"], case["request"]["url"]) for case in cases}

    assert ("/items/{itemId}", "https://api.example.test/items/ITEM-B1") in tested
    assert ("/items/{itemId}", "https://api.example.test/items/ITEM-A1") in tested
    assert ("/orders/{order_number}/pdf", "https://api.example.test/orders/ORD-B1/pdf") in tested


def test_probe_ignores_failed_responses(monkeypatch):
    records = _records()
    before = {account: len(items) for account, items in records.items()}

    _probe(monkeypatch, records, status=404)

    assert {account: len(items) for account, items in records.items()} == before


def test_probe_skips_endpoints_the_browser_already_requested(monkeypatch):
    records = _records()
    records["a"].append(_listing("https://api.example.test/items/ITEM-A1", {"id": "ITEM-A1"}))
    enrich_records_with_openapi(records["a"], SPEC)

    sent = _probe(monkeypatch, records)

    assert "https://api.example.test/items/ITEM-A1" not in sent
    assert "https://api.example.test/items/ITEM-B1" in sent


def test_probe_keeps_successful_non_json_endpoint_discovery(monkeypatch):
    records = _records()
    sent = []

    async def fake_send(client, method, request, headers, timeout_s, max_body):
        sent.append(request["url"])
        return {
            "status": 200,
            "headers": {"content-type": "application/pdf"},
            "body": None,
            "body_size": 128,
            "body_sha256": "pdf-hash",
            "error": None,
        }, 1.0

    monkeypatch.setattr(openapi_probe, "send_request", fake_send)
    asyncio.run(openapi_probe.probe_openapi_endpoints(SPEC, records, CONFIG, {}))

    assert sent
    added = [
        record
        for account_records in records.values()
        for record in account_records
        if record.get("resource_type") == "openapi_probe"
    ]
    assert added
    assert all(record["response"]["body"] is None for record in added)
    assert all(record["response"]["body_sha256"] == "pdf-hash" for record in added)


def test_collection_prefers_data_over_nested_unrelated_arrays():
    body = {
        "metadata": [{"id": "NOT-A-RESOURCE"}],
        "data": [{"invoice_number": "INV-001"}],
    }
    assert openapi_probe._items(body) == [{"invoice_number": "INV-001"}]
    assert openapi_probe._candidate(body["data"][0], "invoice_number") == "INV-001"


def test_probe_requests_endpoint_when_browser_record_is_unusable_binary(monkeypatch):
    # The browser called the PDF endpoint, but its XHR has neither body nor hash, so it can
    # not seed a test case. The probe must fetch the PDF itself.
    records = _records()
    records["a"].append(
        {
            "method": "GET",
            "url": "https://api.example.test/orders/ORD-A1/pdf",
            "request_body": None,
            "resource_type": "xhr",
            "response": {
                "status": 200,
                "headers": {"content-type": "application/pdf"},
                "body": None,
            },
        }
    )
    enrich_records_with_openapi(records["a"], SPEC)

    sent = _probe(monkeypatch, records)

    assert "https://api.example.test/orders/ORD-A1/pdf" in sent
