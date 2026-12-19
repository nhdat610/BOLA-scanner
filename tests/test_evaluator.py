import pytest

from reporter.evaluator import evaluate_report


def test_evaluate_ground_truth_and_keep_review_separate():
    report = {
        "endpoints": [
            {"method": "GET", "endpoint": "/a/{id}", "verdict": "potential_bola"},
            {"method": "GET", "endpoint": "/b/{id}", "verdict": "needs_review"},
            {"method": "GET", "endpoint": "/c/{id}", "verdict": "not_indicated"},
        ]
    }
    truth = {
        "target": "sample",
        "endpoints": [
            {"method": "GET", "endpoint": "/a/{id}", "bola": True},
            {"method": "GET", "endpoint": "/b/{id}", "bola": False},
            {"method": "GET", "endpoint": "/c/{id}", "bola": False},
            {"method": "GET", "endpoint": "/d/{id}", "bola": True},
        ],
    }
    result = evaluate_report(report, truth)
    assert result["metrics"] == {
        "true_positive": 1,
        "false_positive": 0,
        "false_negative": 0,
        "true_negative": 1,
        "needs_review": 1,
        "not_tested": 1,
    }
    assert "unknown_findings" not in result
    assert "missed_after_discovery" not in result["metrics"]


def test_not_tested_vulnerable_endpoint_is_not_false_negative():
    report = {
        "endpoints": [
            {"method": "PUT", "endpoint": "/invoices/{id}/status", "verdict": "not_tested"}
        ]
    }
    truth = {
        "endpoints": [
            {"method": "PUT", "endpoint": "/invoices/{id}/status", "bola": True}
        ]
    }
    result = evaluate_report(report, truth)
    assert result["metrics"]["false_negative"] == 0
    assert result["metrics"]["not_tested"] == 1


def test_missing_scanner_endpoint_is_not_tested_not_false_negative():
    result = evaluate_report(
        {"endpoints": []},
        {"endpoints": [{"method": "GET", "endpoint": "/objects/{id}", "bola": True}]},
    )
    assert result["metrics"]["false_negative"] == 0
    assert result["metrics"]["not_tested"] == 1


def test_conflicting_ground_truth_is_rejected():
    with pytest.raises(ValueError, match="Conflicting ground-truth"):
        evaluate_report(
            {"endpoints": []},
            {"endpoints": [
                {"method": "GET", "endpoint": "/x/{id}", "bola": True},
                {"method": "GET", "endpoint": "/x/{other}", "bola": False},
            ]},
        )


def test_not_tested_endpoints_are_given_a_reason():
    truth = {
        "endpoints": [
            {"method": "PUT", "endpoint": "/a/{id}", "bola": True},
            {"method": "GET", "endpoint": "/b/{id}", "bola": True},
            {"method": "GET", "endpoint": "/c/{id}", "bola": True},
        ]
    }
    traffic = [{"method": "GET", "url": "http://localhost/c/1"}]
    result = evaluate_report({"endpoints": []}, truth, traffic)
    reasons = {row["endpoint"]: row["not_tested_reason"] for row in result["endpoints"]}
    assert reasons == {
        "/a/{param}": "state_changing_method",
        "/b/{param}": "not_observed_in_traffic",
        "/c/{param}": "no_cross_account_case",
    }
    assert result["not_tested_reasons"] == {
        "state_changing_method": 1,
        "not_observed_in_traffic": 1,
        "no_cross_account_case": 1,
    }
