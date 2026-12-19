from analyzer.case_generator import generate_test_cases, replace_identifier


def make_record(url, method="GET", body=None, query=None):
    from urllib.parse import urlsplit, parse_qsl

    if query is None:
        query = [{"name": key, "value": value} for key, value in parse_qsl(urlsplit(url).query)]

    return {
        "method": method,
        "url": url,
        "path": urlsplit(url).path,
        "query_params": query,
        "request_body": body,
    }


def test_replace_path_identifier():
    record = make_record("http://localhost:8888/api/orders/101")

    identifier = {"location": "path", "segment_index": 3}

    result = replace_identifier(record, identifier, "202")

    assert result["url"].endswith("/202")


def test_replace_query_identifier():
    record = make_record("http://localhost:8888/api/orders?user_id=101")

    identifier = {"location": "query", "key": "user_id"}

    result = replace_identifier(record, identifier, "202")

    assert "user_id=202" in result["url"]


def test_replace_body_identifier():
    record = make_record("http://localhost:8888/api/orders", method="POST", body={"user_id": 101})

    identifier = {"location": "body", "field_path": "$.user_id"}

    result = replace_identifier(record, identifier, 202)

    assert result["body"]["user_id"] == 202

    # Original request must remain unchanged.
    assert record["request_body"]["user_id"] == 101


def test_generate_cross_account_test_cases():
    account_records = {
        "account_a": [make_record("http://localhost:8888/api/orders/101")],
        "account_b": [make_record("http://localhost:8888/api/orders/202")],
    }

    result = generate_test_cases(account_records)

    assert result["total_identifiers"] == 2
    assert result["total_test_cases"] == 2

    cases = result["test_cases"]

    assert cases[0]["source_account"] == "account_a"
    assert cases[0]["object_owner_account"] == "account_b"

    assert cases[0]["request"]["url"].endswith("/202")

    assert cases[1]["source_account"] == "account_b"
    assert cases[1]["object_owner_account"] == "account_a"

    assert cases[1]["request"]["url"].endswith("/101")

    assert all(case["executed"] is False for case in cases)


# ---------------------------------------------------------------------------
# Generalisation: decisions never depend on the name of a service or endpoint
# ---------------------------------------------------------------------------


def json_record(url, body, method="GET", request_body=None):
    record = make_record(url, method=method, body=request_body)
    record["response"] = {
        "status": 200,
        "headers": {"content-type": "application/json"},
        "body": body,
    }
    return record


UUID_A = "7ecc2a3d-205b-4730-861e-caebf4cdc23b"
UUID_B = "c407122b-6f3b-41df-b1c1-a1ca501fdda0"


def test_service_prefix_in_path_is_not_treated_as_authentication():
    # "/identity/..." is just a service name; its GET endpoints must be tested.
    account_records = {
        "a": [json_record(f"http://h/identity/api/v2/vehicle/{UUID_A}/location", {"id": UUID_A})],
        "b": [json_record(f"http://h/identity/api/v2/vehicle/{UUID_B}/location", {"id": UUID_B})],
    }
    result = generate_test_cases(account_records)
    assert result["total_test_cases"] == 2
    assert {c["endpoint"] for c in result["test_cases"]} == {
        "/identity/api/v2/vehicle/{id}/location"
    }


def test_auth_words_in_path_do_not_exclude_get_requests():
    account_records = {
        "a": [json_record("http://h/api/sessions/11", {"id": 11})],
        "b": [json_record("http://h/api/sessions/22", {"id": 22})],
    }
    assert generate_test_cases(account_records)["total_test_cases"] == 2


def test_state_changing_request_with_password_is_not_an_object_test():
    login_a = json_record(
        "http://h/api/users/11/password",
        {"id": 11},
        method="POST",
        request_body={"user_id": 11, "password": "x"},
    )
    login_b = json_record(
        "http://h/api/users/22/password",
        {"id": 22},
        method="POST",
        request_body={"user_id": 22, "password": "y"},
    )
    result = generate_test_cases({"a": [login_a], "b": [login_b]})
    assert result["total_test_cases"] == 0
    assert result["stats"]["excluded_credential_request"] > 0


def test_plain_word_segments_never_become_identifiers():
    account_records = {
        "a": [json_record("http://h/api/posts/recent", {"posts": []})],
        "b": [json_record("http://h/api/posts/latest", {"posts": []})],
    }
    assert generate_test_cases(account_records)["total_test_cases"] == 0


def test_strongest_identifier_evidence_runs_first():
    account_records = {
        "a": [
            json_record("http://h/api/orders/1", {"id": 1}),
            json_record(f"http://h/api/vehicle/{UUID_A}", {"id": UUID_A}),
        ],
        "b": [
            json_record("http://h/api/orders/2", {"id": 2}),
            json_record(f"http://h/api/vehicle/{UUID_B}", {"id": UUID_B}),
        ],
    }
    cases = generate_test_cases(account_records)["test_cases"]
    assert len(cases) == 4
    assert [c["endpoint"] for c in cases[:2]] == ["/api/vehicle/{id}"] * 2
    assert cases[0]["priority"] > cases[-1]["priority"]


def test_credential_returning_endpoint_is_ranked_last_not_removed():
    account_records = {
        "a": [
            json_record(f"http://h/api/keys/{UUID_A}", {"token": "t", "id": UUID_A}),
            json_record("http://h/api/docs/11", {"id": 11}),
        ],
        "b": [
            json_record(f"http://h/api/keys/{UUID_B}", {"token": "t", "id": UUID_B}),
            json_record("http://h/api/docs/22", {"id": 22}),
        ],
    }
    cases = generate_test_cases(account_records)["test_cases"]
    assert len(cases) == 4  # nothing removed
    assert cases[0]["endpoint"] == "/api/docs/{id}"
    assert cases[-1]["endpoint"] == "/api/keys/{id}"


def test_max_per_group_limits_candidates_and_is_counted():
    a = [json_record(f"http://h/api/files/{n}", {"id": n}) for n in (1, 2, 3)]
    b = [json_record("http://h/api/files/9", {"id": 9})]
    result = generate_test_cases({"a": a, "b": b}, max_per_group=1)
    from_b = [c for c in result["test_cases"] if c["source_account"] == "b"]
    assert len(from_b) == 1
    assert result["stats"]["excluded_capped"] == 2


def test_openapi_probe_binary_resource_can_seed_cross_account_get_tests():
    def binary_probe(value):
        record = make_record(f"https://api.example.test/invoices/{value}/download-pdf")
        record.update(
            resource_type="openapi_probe",
            openapi_path="/invoices/{invoice_number}/download-pdf",
            openapi_parameters=[
                {"name": "invoice_number", "in": "path", "required": True}
            ],
            response={
                "status": 200,
                "headers": {"content-type": "application/pdf"},
                "body": None,
                "body_size": 128,
                "body_sha256": f"hash-{value}",
            },
        )
        return record

    result = generate_test_cases(
        {
            "account_a": [binary_probe("INV-A")],
            "account_b": [binary_probe("INV-B")],
        }
    )

    assert result["total_test_cases"] == 2
    assert {case["endpoint"] for case in result["test_cases"]} == {
        "/invoices/{invoice_number}/download-pdf"
    }
