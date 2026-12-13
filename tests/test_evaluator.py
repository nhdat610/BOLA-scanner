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
    assert result["metrics"]["true_positive"] == 1
    assert result["metrics"]["false_positive"] == 0
    assert result["metrics"]["false_negative"] == 1
    assert result["metrics"]["true_negative"] == 1
    assert result["metrics"]["needs_review"] == 1
