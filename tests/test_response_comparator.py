from analyzer.response_comparator import (
    is_success_status,
    flatten_json,
    get_json_structure,
    compare_structure,
    find_identifier_in_response,
    analyze_execution_result,
    analyze_responses,
    body_similarity,
    response_similarity,
)


def make_test_case(test_id="TC001", source="account_a", owner="account_b", identifier="202"):
    return {
        "id": test_id,
        "source_account": source,
        "object_owner_account": owner,
        "method": "GET",
        "endpoint": "/api/orders/{id}",
        "location": "path",
        "identifier_key": "path_segment_3",
        "original_value": "101",
        "replacement_value": identifier,
    }


def make_execution_result(
    test_id="TC001", status=200, body=None, executed=True, execution_status="completed"
):
    return {
        "test_case_id": test_id,
        "executed": executed,
        "status": execution_status,
        "response": {"status": status, "body": body, "error": None},
    }


def test_success_status():
    assert is_success_status(200)
    assert is_success_status(201)
    assert not is_success_status(403)
    assert not is_success_status(500)


def test_flatten_json():
    data = {"id": 202, "user": {"id": 10}}

    result = flatten_json(data)

    assert result["$.id"] == 202
    assert result["$.user.id"] == 10


def test_get_json_structure():
    data = {"id": 202, "name": "Example", "active": True}

    result = get_json_structure(data)

    assert result["$"] == "object"
    assert result["$.id"] == "number"
    assert result["$.name"] == "string"
    assert result["$.active"] == "boolean"


def test_compare_same_structure():
    body_a = {"id": 101, "name": "Account A"}

    body_b = {"id": 202, "name": "Account B"}

    result = compare_structure(body_a, body_b)

    assert result["comparable"]
    assert result["same_structure"]
    assert result["different_paths"] == []


def test_compare_different_structure():
    body_a = {"id": 101}

    body_b = {"id": 202, "name": "Example"}

    result = compare_structure(body_a, body_b)

    assert not result["same_structure"]
    assert "$.name" in result["different_paths"]


def test_find_identifier_in_response():
    body = {"carId": "202", "vehicleLocation": {"id": 3}}

    result = find_identifier_in_response(body, "202")

    assert "$.carId" in result


def test_detect_potential_bola():
    test_case = make_test_case(identifier="202")

    execution = make_execution_result(status=200, body={"id": "202", "name": "Account B object"})

    result = analyze_execution_result(execution, test_case)

    assert result["classification"] == "potential_bola"
    assert result["evidence"]["identifier_found"]


def test_detect_denied_access():
    test_case = make_test_case()

    execution = make_execution_result(status=403, body={"error": "Forbidden"})

    result = analyze_execution_result(execution, test_case)

    assert result["classification"] == "not_indicated"


def test_success_without_identifier():
    test_case = make_test_case()

    execution = make_execution_result(status=200, body={"message": "Request successful"})

    result = analyze_execution_result(execution, test_case)

    assert result["classification"] == "needs_review"


def test_skipped_test_case():
    test_case = make_test_case()

    execution = make_execution_result(executed=False, execution_status="skipped")

    result = analyze_execution_result(execution, test_case)

    assert result["classification"] == "not_tested"


def test_non_cross_account_access():
    test_case = make_test_case(source="account_a", owner="account_a")

    execution = make_execution_result(status=200, body={"id": "202"})

    result = analyze_execution_result(execution, test_case)

    assert result["classification"] == "not_indicated"


def test_analyze_all_responses():
    test_cases = [make_test_case()]

    execution_results = [make_execution_result(body={"id": "202"})]

    result = analyze_responses(test_cases, execution_results)

    assert result["total_test_cases"] == 1
    assert result["total_analyzed"] == 1
    assert result["potential_bola"] == 1


def test_redacted_values_do_not_count_as_matching():
    user_a = {"id": 1, "email": "[REDACTED]", "phone": "[REDACTED]", "role": "user"}
    user_b = {"id": 2, "email": "[REDACTED]", "phone": "[REDACTED]", "role": "user"}
    assert body_similarity(user_a, user_b) == 0.5
    assert body_similarity({"email": "[REDACTED]"}, {"email": "[REDACTED]"}) is None


def test_identical_raw_bodies_are_fully_similar_even_when_redacted():
    body = {"email": "[REDACTED]"}
    first = {"body": body, "body_sha256": "abc"}
    assert response_similarity(first, {"body": body, "body_sha256": "abc"}) == 1.0
    assert response_similarity(first, {"body": body, "body_sha256": "def"}) == 0.0
