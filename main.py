"""Command-line interface for BOLA-scanner."""

import argparse
import asyncio
import logging
import sys

from core.config import load_config
from pipeline import default_output_dir, run_evaluate, run_report, run_scan


def build_parser():
    parser = argparse.ArgumentParser(
        prog="bola-scanner",
        description="Automatically test for indicators of BOLA/IDOR in authorized Web/API targets.",
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-v", "--verbose", action="store_true")
    common.add_argument("-q", "--quiet", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)

    scan = commands.add_parser(
        "scan", parents=[common], help="Crawl, generate and execute test cases"
    )
    scan.add_argument("--config", required=True, help="Path to JSON configuration")
    scan.add_argument(
        "--target", help="Override target URL; its host must already be in allowed_hosts"
    )
    scan.add_argument(
        "--output-dir", help="Directory for scan artifacts (default: data/<target-host>)"
    )

    report = commands.add_parser(
        "report",
        parents=[common],
        help="Rebuild the report from saved test data without sending requests",
    )
    report.add_argument(
        "--config", required=True, help="Configuration file (target and thresholds)"
    )
    report.add_argument(
        "--output-dir", help="Directory of saved scan artifacts (default: data/<target-host>)"
    )

    evaluate = commands.add_parser(
        "evaluate", parents=[common], help="Compare a report with manually verified ground truth"
    )
    evaluate.add_argument("--report", required=True)
    evaluate.add_argument("--truth", required=True)
    evaluate.add_argument("--output", help="Optional JSON output path")
    evaluate.add_argument(
        "--traffic", help="Optional network_traffic.json for discovery-miss analysis"
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    level = logging.ERROR if args.quiet else logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(level=level, format="%(levelname)s: %(message)s")
    try:
        if args.command == "scan":
            config = load_config(args.config)
            if args.target:
                config["target_url"] = args.target
            asyncio.run(run_scan(config, args.output_dir or default_output_dir(config)))
        elif args.command == "report":
            config = load_config(args.config)
            run_report(args.output_dir or default_output_dir(config), config["analysis"])
        else:
            run_evaluate(args.report, args.truth, args.output, args.traffic)
        return 0
    except KeyboardInterrupt:
        logging.warning("Operation interrupted by user")
        return 130
    except Exception as error:
        logging.error("%s", error)
        if args.verbose:
            logging.exception("Operation failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
