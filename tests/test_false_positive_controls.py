from analyzer.response_comparator import analyze_execution_result
from analyzer.case_generator import generate_test_cases
from core.redaction import is_sensitive_key
from reporter.report_generator import generate_report

JSON = {"content-type": "application/json"}


def rec(url, body=None, status=200, headers=JSON):
    return {
        "method": "GET",
        "url": url,
        "request_body": None,
        "response": {"status": status, "headers": headers, "body": body},
    }


def test_shared_ids_html_and_duplicates_are_not_tested():
    a = [
        rec("http://h/api/orders/1", {"id": 1}),
        rec("http://h/api/orders/2", {"id": 2}),
        rec("http://h/api/orders/9", {"id": 9}),
        rec("http://h/order/1", None, headers={"content-type": "text/html"}),
    ]
    b = [rec("http://h/api/orders/9", {"id": 9}), rec("http://h/api/orders/5", {"id": 5})]
    cases = generate_test_cases({"a": a, "b": b})["test_cases"]
    urls = [(c["source_account"], c["request"]["url"]) for c in cases]
    assert ("a", "http://h/api/orders/5") in urls
    assert ("b", "http://h/api/orders/1") in urls and ("b", "http://h/api/orders/2") in urls
    assert all("/9" not in url for _, url in urls)  # shared -> never tested
    assert len(urls) == len(set(urls))  # no duplicates
    assert not any("/order/" in url for _, url in urls)  # HTML route skipped
    assert all(c["shared_values_at_endpoint"] == 1 for c in cases)


def test_opaque_identifier_after_singular_resource():
    a = [rec("http://h/api/vehicle/AB12CD", {"id": "AB12CD"})]
    b = [rec("http://h/api/vehicle/ZX99YY", {"id": "ZX99YY"})]
    assert generate_test_cases({"a": a, "b": b})["total_test_cases"] == 2


def _run(attack, owner, anonymous, shared=0):
    case = {
        "id": "TC001",
        "source_account": "a",
        "object_owner_account": "b",
        "method": "GET",
        "endpoint": "/x/{id}",
        "location": "path",
        "identifier_key": "path_segment",
        "original_value": "1",
        "replacement_value": "2",
        "shared_values_at_endpoint": shared,
    }
    result = {
        "test_case_id": "TC001",
        "executed": True,
        "status": "completed",
        "controls_run": True,
        "response": attack,
        "owner_response": owner,
        "anonymous_response": anonymous,
    }
    return analyze_execution_result(result, case)["classification"]


def resp(status, body=None):
    return {"status": status, "body": body}


def test_comparator_controls():
    data = {"id": 2, "name": "x"}
    assert _run(resp(200, data), resp(200, data), resp(401)) == "potential_bola"
    assert _run(resp(200, data), resp(200, data), resp(200, data)) == "not_indicated"  # public
    assert (
        _run(resp(200, {"id": 2, "error": "denied"}), resp(200, data), resp(401)) == "not_indicated"
    )
    assert _run(resp(403), resp(200, data), resp(401)) == "not_indicated"
    assert _run(resp(200, data), resp(200, data), resp(401), shared=3) == "needs_review"


def test_report_conclusion():
    def item(c):
        return {"test_case_id": "T", "method": "GET", "endpoint": "/e", "classification": c}

    def verdict(*classes):
        return generate_report({"results": [item(c) for c in classes]})["conclusion"]["verdict"]

    assert verdict("potential_bola", "not_indicated") == "bola_indicated"
    assert verdict("needs_review", "not_indicated") == "needs_review"
    assert verdict("not_indicated") == "no_bola_indicated"
    assert verdict("not_tested") == "not_tested"


def test_redaction_keeps_identifiers():
    assert is_sensitive_key("access_token") and is_sensitive_key("userEmail")
    assert not is_sensitive_key("orderNumber") and not is_sensitive_key("id")
