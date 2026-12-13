"""Compare scanner endpoint findings with manually verified ground truth."""

import json
import re
from collections import Counter
from pathlib import Path

from analyzer.identifier_analyzer import (
    collect_response_identifier_values,
    get_endpoint_template,
    openapi_endpoint_template,
)

# {id}, {slug} and {username} are equivalent when matching endpoints.
_PATH_PARAMETER = re.compile(r"\{[^{}]+\}")

_VERDICT_PRIORITY = {
    "not_tested": 0,
    "not_indicated": 1,
    "needs_review": 2,
    "potential_bola": 3,
}


def _normalize_endpoint(endpoint):
    """Normalize endpoint paths for structural comparison."""
    if not isinstance(endpoint, str) or not endpoint.strip():
        return "/"

    endpoint = endpoint.strip()
    endpoint = _PATH_PARAMETER.sub("{param}", endpoint)

    if not endpoint.startswith("/"):
        endpoint = "/" + endpoint

    endpoint = re.sub(r"/+", "/", endpoint)
    return endpoint.rstrip("/") or "/"


def _key(method, endpoint):
    """Build a comparable method + endpoint key."""
    return (
        str(method or "").upper(),
        _normalize_endpoint(endpoint),
    )


def _observed_endpoints(traffic):
    """Return endpoints observed in traffic, using response provenance."""
    if not traffic:
        return set()

    if isinstance(traffic, list):
        records = traffic
    elif isinstance(traffic, dict):
        records = traffic.get("requests", [])
    else:
        return set()

    if not isinstance(records, list):
        return set()

    path_known_values = collect_response_identifier_values(records)

    observed = set()

    for record in records:
        if not isinstance(record, dict):
            continue

        url = record.get("url")
        if not url:
            continue

        endpoint = openapi_endpoint_template(record, get_endpoint_template(url, path_known_values))
        observed.add(_key(record.get("method"), endpoint))

    return observed


def _aggregate_report_endpoints(report_items):
    """Group report rows by endpoint and retain the strongest verdict."""
    grouped = {}

    for item in report_items:
        if not isinstance(item, dict):
            continue

        key = _key(item.get("method"), item.get("endpoint"))
        verdict = item.get("verdict", "not_tested")

        if verdict not in _VERDICT_PRIORITY:
            verdict = "not_tested"

        current = grouped.get(key)

        if current is None:
            grouped[key] = {
                **item,
                "method": key[0],
                "endpoint": key[1],
                "verdict": verdict,
            }
            continue

        current_verdict = current.get("verdict", "not_tested")

        if _VERDICT_PRIORITY[verdict] > _VERDICT_PRIORITY[current_verdict]:
            current["verdict"] = verdict

    return grouped


def _build_ground_truth(truth_items):
    """Build endpoint-level ground truth and reject conflicting labels."""
    truth = {}

    for item in truth_items:
        if not isinstance(item, dict):
            continue

        key = _key(item.get("method"), item.get("endpoint"))

        if key in truth and truth[key].get("bola") != item.get("bola"):
            raise ValueError(f"Conflicting ground-truth labels for {key[0]} {key[1]}.")

        truth[key] = item

    return truth


def evaluate_report(report, ground_truth, traffic=None):
    """Compare scanner results with manually verified endpoint ground truth.

    Only endpoints explicitly listed in ground truth contribute to TP/FP/TN/FN.
    needs_review and not_tested are reported separately.
    """
    truth_items = ground_truth.get("endpoints", [])
    report_items = report.get("endpoints", [])

    truth = _build_ground_truth(truth_items)
    detected = _aggregate_report_endpoints(report_items)

    observed = _observed_endpoints(traffic) if traffic is not None else set()

    counts = Counter()
    rows = []

    for key, expected in truth.items():
        actual = detected.get(key, {})
        bola = expected.get("bola", False)

        verdict = actual.get("verdict", "not_tested")
        if verdict not in _VERDICT_PRIORITY:
            verdict = "not_tested"

        discovered = key in observed if traffic is not None else None

        if verdict == "needs_review":
            outcome = "needs_review"

        elif verdict == "potential_bola":
            if bola:
                outcome = "true_positive"
            else:
                outcome = "false_positive"

        elif verdict == "not_tested":
            outcome = "not_tested"

            if bola:
                counts["false_negative"] += 1

                if traffic is not None:
                    if discovered is False:
                        counts["missed_not_discovered"] += 1
                    elif discovered is True:
                        counts["missed_after_discovery"] += 1

        elif bola:
            # The endpoint is known to be vulnerable, but the scanner
            # reported no BOLA indicator.
            outcome = "false_negative"

            if discovered is False:
                counts["missed_not_discovered"] += 1
            elif discovered is True:
                counts["missed_after_discovery"] += 1

        else:
            outcome = "true_negative"

        counts[outcome] += 1

        rows.append(
            {
                "method": key[0],
                "endpoint": key[1],
                "expected_bola": bola,
                "discovered": discovered,
                "scanner_verdict": verdict,
                "outcome": outcome,
                "source": expected.get("source"),
            }
        )

    unknown_findings = [
        {
            "method": key[0],
            "endpoint": key[1],
            "verdict": item.get("verdict"),
        }
        for key, item in detected.items()
        if key not in truth and item.get("verdict") in {"potential_bola", "needs_review"}
    ]

    summary = report.get("summary", {})

    return {
        "target": ground_truth.get("target"),
        "reference_endpoints": len(truth),
        "scanner_endpoints": len(detected),
        "test_cases": {
            "generated": summary.get("total_test_cases", 0),
            "executed": summary.get("executed", 0),
            "not_tested": summary.get("not_tested", 0),
        },
        "metrics": {
            "true_positive": counts["true_positive"],
            "false_positive": counts["false_positive"],
            "false_negative": counts["false_negative"],
            "true_negative": counts["true_negative"],
            "needs_review": counts["needs_review"],
            "not_tested": counts["not_tested"],
            "missed_not_discovered": counts["missed_not_discovered"],
            "missed_after_discovery": counts["missed_after_discovery"],
        },
        "unknown_findings": unknown_findings,
        "endpoints": rows,
        "note": (
            "Only endpoints listed in the ground truth enter the TP/FP/TN/FN matrix; "
            "scanner findings on unlisted endpoints are in unknown_findings. needs_review is "
            "reported separately. A vulnerable endpoint that was not tested counts as a "
            "false negative (and also as not_tested). Discovery misses are classified only "
            "when a traffic file is supplied."
        ),
    }


def load_ground_truth(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))

    if not isinstance(data, dict) or not isinstance(data.get("endpoints"), list):
        raise ValueError("Ground truth must contain an endpoints list.")

    for item in data["endpoints"]:
        if not isinstance(item, dict) or not {"method", "endpoint", "bola"} <= item.keys():
            raise ValueError("Each ground-truth endpoint needs method, endpoint and bola fields.")

        if not isinstance(item["bola"], bool):
            raise ValueError("Ground-truth bola values must be booleans.")

    _build_ground_truth(data["endpoints"])

    return data
