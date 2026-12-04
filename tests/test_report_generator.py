from reporter.report_generator import generate_report


def test_generate_report():
    analysis_result = {
        "total_test_cases": 3,
        "total_analyzed": 3,
        "results": [
            {
                "test_case_id": "TC001",
                "classification": "potential_bola"
            },
            {
                "test_case_id": "TC002",
                "classification": "needs_review"
            },
            {
                "test_case_id": "TC003",
                "classification": "not_indicated"
            }
        ]
    }

    report = generate_report(analysis_result)

    summary = report["summary"]

    assert summary["total_test_cases"] == 3
    assert summary["total_analyzed"] == 3
    assert summary["potential_bola"] == 1
    assert summary["needs_review"] == 1
    assert summary["not_indicated"] == 1

    assert len(report["findings"]) == 3


def test_empty_report():
    analysis_result = {
        "total_test_cases": 0,
        "total_analyzed": 0,
        "results": []
    }

    report = generate_report(analysis_result)

    assert report["summary"]["total_test_cases"] == 0
    assert report["summary"]["potential_bola"] == 0
    assert report["findings"] == []