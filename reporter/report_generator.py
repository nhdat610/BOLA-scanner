from collections import Counter


def generate_report(analysis_result):
    """
    Generate the final BOLA report.
    """
    results = analysis_result.get("results", [])

    summary = Counter(
        item["classification"]
        for item in results
    )

    return {
        "report_name": "BOLA-scanner Report",
        "summary": {
            "total_test_cases": analysis_result.get(
                "total_test_cases", 0
            ),
            "total_analyzed": len(results),
            "potential_bola": summary["potential_bola"],
            "needs_review": summary["needs_review"],
            "not_indicated": summary["not_indicated"]
        },
        "findings": results
    }


def print_report(report):
    """
    Display the final report on the CLI.
    """
    summary = report["summary"]

    print()
    print("=" * 60)
    print("BOLA ANALYSIS REPORT")
    print("=" * 60)

    print(
        f"Total test cases: "
        f"{summary['total_test_cases']}"
    )

    print(
        f"Analyzed: "
        f"{summary['total_analyzed']}"
    )

    print(
        f"Potential BOLA: "
        f"{summary['potential_bola']}"
    )

    print(
        f"Needs review: "
        f"{summary['needs_review']}"
    )

    print(
        f"Not indicated: "
        f"{summary['not_indicated']}"
    )

    print()
    print("-" * 60)
    print("DETAILED RESULTS")
    print("-" * 60)

    for item in report["findings"]:

        print()
        print(f"Test case: {item['test_case_id']}")
        print(f"Endpoint: {item['method']} {item['endpoint']}")

        print(
            f"Source account: "
            f"{item['source_account']}"
        )

        print(
            f"Object owner: "
            f"{item['object_owner_account']}"
        )

        print(
            f"HTTP status: "
            f"{item['response_status']}"
        )

        print(
            f"Classification: "
            f"{item['classification']}"
        )

        print(f"Reason: {item['reason']}")

        evidence = item["evidence"]

        if evidence["identifier_found"]:
            print(
                f"Identifier found at: "
                f"{', '.join(evidence['identifier_paths'])}"
            )

        structure = evidence.get("response_structure")

        if structure is not None:
            print(
                f"Same response structure: "
                f"{structure['same_structure']}"
            )

    print()
    print("=" * 60)