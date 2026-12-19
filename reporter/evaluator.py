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

from core.config import SAFE_METHODS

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

    endpoint = _PATH_PARAMETER.sub("{param}", endpoint.strip())
    if not endpoint.startswith("/"):
        endpoint = "/" + endpoint
    endpoint = re.sub(r"/+", "/", endpoint)
    return endpoint.rstrip("/") or "/"


def _key(method, endpoint):
    return str(method or "").upper(), _normalize_endpoint(endpoint)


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
        if not isinstance(record, dict) or not record.get("url"):
            continue
        endpoint = openapi_endpoint_template(
            record, get_endpoint_template(record["url"], path_known_values)
        )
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
            grouped[key] = {**item, "method": key[0], "endpoint": key[1], "verdict": verdict}
        elif _VERDICT_PRIORITY[verdict] > _VERDICT_PRIORITY[current["verdict"]]:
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


def _not_tested_reason(method, discovered):
    """Explain why a labelled endpoint produced no verdict (diagnostic only)."""
    if method not in SAFE_METHODS:
        # Run only when mutation is enabled and both accounts called the endpoint.
        return "state_changing_method"
    if discovered is False:
        # The UI never called it and no OpenAPI probe covers it.
        return "not_observed_in_traffic"
    # Seen, but there is no usable owner/source pair (one account only, a non-JSON
    # response, an expired token ...).
    return "no_cross_account_case"


def evaluate_report(report, ground_truth, traffic=None):
    """Evaluate only labeled endpoints; untested endpoints are not false negatives.

    TP/FP/FN/TN are assigned only when the scanner has a conclusive verdict.
    needs_review and not_tested are counted separately.
    """
    truth = _build_ground_truth(ground_truth.get("endpoints", []))
    detected = _aggregate_report_endpoints(report.get("endpoints", []))
    observed = _observed_endpoints(traffic) if traffic is not None else set()
    counts = Counter()
    reasons = Counter()
    rows = []

    for key, expected in truth.items():
        actual = detected.get(key, {})
        bola = expected.get("bola", False)
        verdict = actual.get("verdict", "not_tested")
        if verdict not in _VERDICT_PRIORITY:
            verdict = "not_tested"

        if verdict == "needs_review":
            outcome = "needs_review"
        elif verdict == "not_tested":
            outcome = "not_tested"
        elif verdict == "potential_bola":
            outcome = "true_positive" if bola else "false_positive"
        else:  # not_indicated
            outcome = "false_negative" if bola else "true_negative"

        counts[outcome] += 1
        discovered = key in observed if traffic is not None else None
        row = {
            "method": key[0],
            "endpoint": key[1],
            "expected_bola": bola,
            "discovered": discovered,
            "scanner_verdict": verdict,
            "outcome": outcome,
            "source": expected.get("source"),
        }
        if outcome == "not_tested":
            row["not_tested_reason"] = _not_tested_reason(key[0], discovered)
            reasons[row["not_tested_reason"]] += 1
        rows.append(row)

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
        },
        "not_tested_reasons": dict(reasons),
        "endpoints": rows,
        "note": (
            "TP/FP/FN/TN are calculated only for endpoints with a conclusive scanner verdict. "
            "needs_review and not_tested are reported separately; not_tested is not counted "
            "as a false negative."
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
