"""High-level scan, report and evaluation workflows."""

import json
import logging
from pathlib import Path
from urllib.parse import urlsplit

from analyzer.case_generator import generate_test_cases
from auth.auth_manager import refresh_sessions
from analyzer.response_comparator import analyze_responses
from collector.normalizer import normalize_and_deduplicate
from collector.openapi_parser import (
    discover_openapi,
    enrich_records_with_openapi,
    fetch_openapi,
    find_spec_in_records,
    parse_openapi_file,
)
from collector.openapi_probe import probe_openapi_endpoints
from core.config import section
from core.scope import Scope
from crawler.crawler import crawl
from crawler.network_collector import NetworkCollector
from executor.runner import execute_test_cases
from reporter.evaluator import evaluate_report, load_ground_truth
from reporter.report_generator import generate_report, print_report

logger = logging.getLogger(__name__)


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def default_output_dir(config):
    """data/<host[-port]> of the target URL."""
    parts = urlsplit(config["target_url"])
    name = parts.hostname or "target"
    return Path("data") / (f"{name}-{parts.port}" if parts.port else name)


async def _collect_account(config, scope, account):
    crawl_config = section(config, "crawl")
    collector = NetworkCollector(
        scope,
        max_response_body=crawl_config["max_response_body"],
        quiet_ms=crawl_config["network_quiet_ms"],
        quiet_timeout_ms=crawl_config["network_quiet_timeout_ms"],
    )
    account_config = {**config, "auth": {**config["auth"], "active_account": account}}
    pages, session = await crawl(account_config, scope, collector)
    records = normalize_and_deduplicate(collector.records)
    for record in records:
        record["account"] = account
    logger.info(
        "Account %s: %d pages, %d requests, %d unique requests",
        account,
        len(pages),
        len(collector.records),
        len(records),
    )
    return records, session


async def _load_openapi(config, scope, records):
    options = section(config, "openapi")
    if options["file"]:
        return parse_openapi_file(options["file"])
    if options["url"]:
        return await fetch_openapi(options["url"], scope)
    captured = find_spec_in_records(records)
    if captured:
        logger.info("OpenAPI specification detected in captured traffic")
        return captured
    if options["auto_discover"]:
        logger.info("Searching conventional OpenAPI locations within scope")
        return await discover_openapi(scope)
    return None


async def run_scan(config, output_dir):
    output = Path(output_dir)
    scope = Scope.from_config(config)
    accounts = list(config["auth"].get("accounts", {})) or ["anonymous"]

    account_records, sessions = {}, {}
    for account in accounts:
        account_records[account], sessions[account] = await _collect_account(config, scope, account)
    all_records = [record for records in account_records.values() for record in records]

    # Browser tokens may expire within minutes (e.g. a 300 s JWT); renew them before any
    # request that is sent outside the browser.
    await refresh_sessions(config, sessions)

    spec = await _load_openapi(config, scope, all_records)
    if spec:
        for records in account_records.values():
            enrich_records_with_openapi(records, spec)
        await probe_openapi_endpoints(spec, account_records, config, sessions)
        all_records = [record for records in account_records.values() for record in records]
        save_json(output / "openapi_spec.json", spec)
    save_json(
        output / "network_traffic.json",
        {"total_requests": len(all_records), "accounts": accounts, "requests": all_records},
    )

    analysis = generate_test_cases(
        account_records, max_per_group=section(config, "generation")["max_per_group"]
    )
    save_json(output / "identifiers_and_test_cases.json", analysis)

    await refresh_sessions(config, sessions)
    execution = await execute_test_cases(analysis["test_cases"], config, sessions)
    save_json(
        output / "test_execution.json",
        {
            "total_test_cases": len(analysis["test_cases"]),
            "total_execution_results": len(execution),
            "results": execution,
        },
    )

    response_analysis = analyze_responses(analysis["test_cases"], execution, config["analysis"])
    report = generate_report(
        response_analysis,
        meta={
            "accounts": accounts,
            "allow_mutation": section(config, "execution")["allow_mutation"],
            "generation_stats": analysis["stats"],
            "openapi_used": bool(spec),
        },
    )
    save_json(output / "bola_report.json", report)
    print_report(report)
    logger.info("Scan artifacts saved to %s", output.resolve())
    return report


def run_report(output_dir, thresholds=None):
    """Rebuild the report from saved test data without sending any request."""
    output = Path(output_dir)
    analysis = load_json(output / "identifiers_and_test_cases.json")
    execution = load_json(output / "test_execution.json")
    response_analysis = analyze_responses(analysis["test_cases"], execution["results"], thresholds)
    report_path = output / "bola_report.json"
    # Accounts and scan settings are only known at scan time: keep them from the previous report.
    meta = load_json(report_path).get("coverage", {}) if report_path.is_file() else {}
    meta["generation_stats"] = analysis.get("stats")
    report = generate_report(response_analysis, meta=meta)
    save_json(report_path, report)
    print_report(report)
    return report


def run_evaluate(report_path, truth_path, output_path=None, traffic_path=None):
    result = evaluate_report(
        load_json(report_path),
        load_ground_truth(truth_path),
        load_json(traffic_path) if traffic_path else None,
    )
    if output_path:
        save_json(output_path, result)
    print(json.dumps(result["metrics"], indent=2))
    return result
