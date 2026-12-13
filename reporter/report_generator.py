"""Build the BOLA report and print it on the CLI."""

from collections import Counter, defaultdict


CLASS_ORDER = ["potential_bola", "needs_review", "not_indicated", "not_tested"]

VERDICT_TITLES = {
    "bola_indicated": "BOLA INDICATORS FOUND",
    "needs_review": "NO CONFIRMED INDICATOR - MANUAL REVIEW NEEDED",
    "no_bola_indicated": "NO BOLA INDICATORS OBSERVED",
    "not_tested": "NOT CONCLUSIVE - NO CROSS-ACCOUNT TEST WAS EXECUTED",
}


def _endpoint_label(item):
    return f"{item.get('method')} {item.get('endpoint')}"


def _endpoint_summaries(results):
    grouped = defaultdict(Counter)

    for item in results:
        key = (
            item.get("method"),
            item.get("endpoint"),
            item.get("location"),
            item.get("identifier_key"),
        )
        grouped[key][item.get("classification")] += 1

    summaries = []

    for (method, endpoint, location, key), counts in grouped.items():
        if counts["potential_bola"]:
            verdict = "potential_bola"
        elif counts["needs_review"]:
            verdict = "needs_review"
        elif counts["not_indicated"]:
            verdict = "not_indicated"
        else:
            verdict = "not_tested"

        summaries.append(
            {
                "method": method,
                "endpoint": endpoint,
                "identifier_location": location,
                "identifier_key": key,
                "verdict": verdict,
                "tests": sum(counts.values()),
                **{name: counts[name] for name in CLASS_ORDER},
            }
        )

    summaries.sort(key=lambda row: (CLASS_ORDER.index(row["verdict"]), str(row["endpoint"])))
    return summaries


def build_conclusion(results, endpoints):
    counts = Counter(item.get("classification") for item in results)
    tested = counts["potential_bola"] + counts["needs_review"] + counts["not_indicated"]

    flagged = [row for row in endpoints if row["verdict"] == "potential_bola"]
    review = [row for row in endpoints if row["verdict"] == "needs_review"]

    def names(rows):
        return sorted({_endpoint_label(row) for row in rows})

    if flagged:
        verdict = "bola_indicated"
        message = (
            f"BOLA indicators were found on {len(names(flagged))} "
            f"endpoint(s): a cross-account request returned another "
            f"account's non-public data. Verify them manually before "
            f"reporting a vulnerability."
        )
    elif review:
        verdict = "needs_review"
        message = (
            f"No confirmed BOLA indicator, but {len(names(review))} "
            f"endpoint(s) returned inconclusive results that need manual "
            f"review."
        )
    elif tested:
        verdict = "no_bola_indicated"
        message = (
            f"No BOLA indicator was observed in {tested} executed "
            f"cross-account test(s). This is not proof of absence: only the "
            f"discovered endpoints and the allowed (safe) methods were "
            f"tested."
        )
    else:
        verdict = "not_tested"
        message = (
            "No cross-account test was executed, so nothing can be "
            "concluded. See coverage for the reasons."
        )

    if counts["not_tested"] and verdict != "not_tested":
        message += f" {counts['not_tested']} test case(s) were not run."

    return {
        "verdict": verdict,
        "title": VERDICT_TITLES[verdict],
        "message": message,
        "potential_bola_endpoints": names(flagged),
        "needs_review_endpoints": names(review),
        "needs_review_test_cases": [
            item.get("test_case_id")
            for item in results
            if item.get("classification") == "needs_review"
        ],
    }


def generate_report(analysis_result, meta=None):
    """Generate the final BOLA report with an overall conclusion."""
    meta = meta or {}
    results = analysis_result.get("results", [])

    summary = Counter(item["classification"] for item in results)

    endpoints = _endpoint_summaries(results)
    conclusion = build_conclusion(results, endpoints)

    not_tested_reasons = Counter(
        item.get("reason") for item in results if item.get("classification") == "not_tested"
    )

    findings = sorted(
        results,
        key=lambda item: (
            CLASS_ORDER.index(item.get("classification"))
            if item.get("classification") in CLASS_ORDER
            else len(CLASS_ORDER)
        ),
    )

    return {
        "report_name": "BOLA-scanner Report",
        "conclusion": conclusion,
        "summary": {
            "total_test_cases": analysis_result.get("total_test_cases", 0),
            "total_analyzed": len(results),
            "executed": (
                summary["potential_bola"] + summary["needs_review"] + summary["not_indicated"]
            ),
            "potential_bola": summary["potential_bola"],
            "needs_review": summary["needs_review"],
            "not_indicated": summary["not_indicated"],
            "not_tested": summary["not_tested"],
        },
        "coverage": {
            "accounts": meta.get("accounts"),
            "allow_mutation": meta.get("allow_mutation"),
            "test_case_filtering": meta.get("generation_stats"),
            "openapi_used": meta.get("openapi_used", False),
            "not_tested_reasons": dict(not_tested_reasons),
        },
        "endpoints": endpoints,
        "findings": findings,
    }


def _print_finding(item):
    print()
    print(
        f"Test case: {item.get('test_case_id')}  "
        f"[{item.get('classification')}"
        f"{', confidence ' + item['confidence'] if item.get('confidence') else ''}]"
    )
    print(f"Endpoint: {item.get('method')} {item.get('endpoint')}")
    print(f"Request: {item.get('request_url')}")
    print(f"Source account: {item.get('source_account')}")
    print(f"Object owner: {item.get('object_owner_account')}")
    print(
        f"Identifier: {item.get('identifier_key')} "
        f"{item.get('original_value')} -> {item.get('replacement_value')}"
    )
    print(f"HTTP status: {item.get('response_status')}")
    print(f"Reason: {item.get('reason')}")

    evidence = item.get("evidence") or {}
    print(
        f"Evidence: owner status={evidence.get('status_comparison', {}).get('owner_status')}, "
        f"anonymous status={evidence.get('status_comparison', {}).get('anonymous_status')}, "
        f"similarity to owner data={evidence.get('owner_similarity')}"
    )

    if evidence.get("identifier_found"):
        print(f"Identifier found at: {', '.join(evidence['identifier_paths'])}")

    if evidence.get("response_snippet"):
        print(f"Response snippet: {evidence['response_snippet']}")


def print_report(report):
    """Print the conclusion, the endpoints, then only the findings that need a human."""
    summary = report["summary"]
    conclusion = report.get("conclusion", {})

    print()
    print("=" * 60)
    print("BOLA ANALYSIS REPORT")
    print("=" * 60)
    print(f"CONCLUSION: {conclusion.get('title')}")
    print(conclusion.get("message", ""))

    print()
    print(f"Total test cases: {summary['total_test_cases']}")
    print(f"Executed: {summary['executed']}")
    print(f"Potential BOLA: {summary['potential_bola']}")
    print(f"Needs review: {summary['needs_review']}")
    print(f"Not indicated: {summary['not_indicated']}")
    print(f"Not tested: {summary['not_tested']}")

    coverage = report.get("coverage") or {}
    reasons = coverage.get("not_tested_reasons") or {}
    for reason, count in reasons.items():
        print(f"  not tested ({count}): {reason}")

    filtering = coverage.get("test_case_filtering") or {}
    if filtering:
        print(
            "Filtered before execution: "
            + ", ".join(
                f"{name.replace('excluded_', '')}={value}" for name, value in filtering.items()
            )
        )

    endpoints = report.get("endpoints") or []
    if endpoints:
        print()
        print("-" * 60)
        print("ENDPOINTS")
        print("-" * 60)
        for row in endpoints:
            print(
                f"[{row['verdict']:<14}] {row['method']} {row['endpoint']} "
                f"({row['identifier_location']}:{row['identifier_key']}) "
                f"tests={row['tests']}"
            )

    flagged = [
        item
        for item in report.get("findings", [])
        if item.get("classification") in ("potential_bola", "needs_review")
    ]

    if flagged:
        print()
        print("-" * 60)
        print("FINDINGS TO VERIFY")
        print("-" * 60)
        for item in flagged:
            _print_finding(item)

    print()
    print("Full details of every test case are in the JSON report.")
    print("=" * 60)
