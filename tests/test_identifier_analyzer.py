from analyzer.identifier_analyzer import (
    analyze_request,
    collect_response_identifier_values,
    collect_response_values,
    get_endpoint_template,
    identifier_score,
    is_identifier_key,
)


def analyze_requests(records, account):
    known = collect_response_values(records)
    path_known = collect_response_identifier_values(records)
    return [
        item for record in records for item in analyze_request(record, account, known, path_known)
    ]


def test_identifier_key():
    assert is_identifier_key("id")
    assert is_identifier_key("user_id")
    assert is_identifier_key("productId")
    assert is_identifier_key("uuid")

    assert is_identifier_key("username")
    assert is_identifier_key("slug")
    assert is_identifier_key("author")


def test_endpoint_template():
    url = "https://example.com/api/orders/101"

    result = get_endpoint_template(url)

    assert result == "/api/orders/{id}"


def test_extract_path_identifier():
    record = {
        "method": "GET",
        "url": "https://example.com/api/orders/101",
        "query_params": [],
        "request_body": None,
    }

    result = analyze_request(record, "account_a")

    assert len(result) == 1
    assert result[0]["location"] == "path"
    assert result[0]["value"] == "101"


def test_extract_query_identifier():
    record = {
        "method": "GET",
        "url": "https://example.com/api/orders?user_id=101",
        "query_params": [{"name": "user_id", "value": "101"}],
        "request_body": None,
    }

    result = analyze_request(record, "account_a")

    assert len(result) == 1
    assert result[0]["location"] == "query"


def test_extract_json_body_identifier():
    record = {
        "method": "POST",
        "url": "https://example.com/api/orders",
        "query_params": [],
        "request_body": {"order_id": 101, "user": {"user_id": 202}},
    }

    result = analyze_request(record, "account_a")

    assert len(result) == 2

    values = {item["value"] for item in result}

    assert values == {101, 202}


def test_ignore_redacted_identifier():
    record = {
        "method": "GET",
        "url": "https://example.com/api/orders?user_id=%5BREDACTED%5D",
        "query_params": [{"name": "user_id", "value": "[REDACTED]"}],
        "request_body": None,
    }

    result = analyze_request(record, "account_a")

    assert len(result) == 0


def _json_record(url, body):
    return {
        "method": "GET",
        "url": url,
        "response": {"status": 200, "body": body},
    }


def test_slug_path_identifier_needs_provenance():
    # A slug is a plain word: it is an identifier only because the application
    # itself returned that value (here, in the response of the same request).
    url = "https://api.example.test/api/articles/how-to-learn-python"
    record = _json_record(url, {"slug": "how-to-learn-python"})
    result = analyze_requests([record], "account_a")
    assert any(
        item["location"] == "path" and item["value"] == "how-to-learn-python" for item in result
    )
    assert get_endpoint_template(url, {"how-to-learn-python"}) == "/api/articles/{id}"


def test_username_path_identifier_with_provenance():
    url = "https://api.example.test/api/profiles/jane_doe"
    record = _json_record(url, {"username": "jane_doe"})
    result = analyze_requests([record], "account_a")
    assert any(item["location"] == "path" and item["value"] == "jane_doe" for item in result)


def test_plain_word_segment_is_not_an_identifier():
    # "recent" / "login" / "identity" carry no identifier signal at all.
    for url in (
        "https://h/api/posts/recent",
        "https://h/api/auth/login",
        "https://h/identity/api/v2/user/dashboard",
    ):
        result = analyze_request({"method": "GET", "url": url}, "account_a")
        assert [i for i in result if i["location"] == "path"] == []
        assert "{id}" not in get_endpoint_template(url)


def test_service_name_in_path_does_not_hide_a_uuid():
    url = "https://h/identity/api/v2/vehicle/7ecc2a3d-205b-4730-861e-caebf4cdc23b/location"
    result = analyze_request({"method": "GET", "url": url}, "account_a")
    path_items = [i for i in result if i["location"] == "path"]
    assert len(path_items) == 1
    assert path_items[0]["signals"] == ["uuid"]
    assert get_endpoint_template(url) == "/identity/api/v2/vehicle/{id}/location"


def test_opaque_code_in_path():
    result = analyze_request(
        {"method": "GET", "url": "https://h/api/tickets/T1CXZLYC6640ZP8B3"},
        "account_a",
    )
    assert [i["signals"] for i in result if i["location"] == "path"] == [["opaque"]]


def test_unusual_field_name_is_found_by_value():
    # The field name is not in any list; the UUID value is enough.
    record = {
        "method": "POST",
        "url": "https://h/api/things",
        "request_body": {"vehicle_ref": "7ecc2a3d-205b-4730-861e-caebf4cdc23b"},
    }
    result = analyze_request(record, "account_a")
    assert [i["key"] for i in result if i["location"] == "body"] == ["vehicle_ref"]


def test_unusual_field_name_is_found_by_provenance():
    record = {
        "method": "GET",
        "url": "https://h/api/reports?ref=alpha-beta",
        "query_params": [{"name": "ref", "value": "alpha-beta"}],
    }
    assert [i for i in analyze_request(record, "a") if i["location"] == "query"] == []
    found = analyze_request(record, "a", known_values={"alpha-beta"})
    assert [i["signals"] for i in found if i["location"] == "query"] == [["provenance"]]


def test_pagination_and_search_parameters_are_not_identifiers():
    record = {
        "method": "GET",
        "url": "https://h/api/items?page=2&limit=30&offset=60&q=AB12CD34",
        "query_params": [
            {"name": "page", "value": "2"},
            {"name": "limit", "value": "30"},
            {"name": "offset", "value": "60"},
            {"name": "q", "value": "AB12CD34"},
        ],
    }
    assert [
        i for i in analyze_request(record, "a", {"2", "30", "60"}) if i["location"] == "query"
    ] == []


def test_pager_number_in_path_is_not_an_identifier():
    result = analyze_request({"method": "GET", "url": "https://h/api/items/page/2"}, "a")
    assert [i for i in result if i["location"] == "path"] == []


def test_collect_response_values():
    records = [
        _json_record("https://h/a", {"items": [{"id": 5, "name": "x y"}], "n": 1.5}),
        {"method": "GET", "url": "https://h/b"},
    ]
    values = collect_response_values(records)
    assert {"5", "x y"} <= values
    assert "1.5" not in values


def test_score_prefers_stronger_signals():
    assert identifier_score(["uuid"]) > identifier_score(["numeric"])
    assert identifier_score(["uuid", "key_name"]) > identifier_score(["uuid"])


def test_extract_identifier_from_response():
    record = {
        "method": "GET",
        "url": "https://api.example.test/api/articles/example-slug",
        "response": {
            "status": 200,
            "body": {"article": {"slug": "example-slug", "author": {"username": "jane"}}},
        },
    }
    result = analyze_request(record, "account_a")
    response_values = {item["value"] for item in result if item["location"] == "response"}
    assert {"example-slug", "jane"}.issubset(response_values)
