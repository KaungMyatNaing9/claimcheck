"""Run extract and scan against a configured model, then score the result.

The replay file stores each assistant message in call order: the extraction
response, then one verdict response per claim the scan sent to the model, then
a confirmation response after each proposed contradicted label. That is the
file ``claimcheck scan --replay`` reads.

This module does not call a model unless an API key is set or the caller
passes a client. Tests pass a fake client and do not use the network.
"""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from claimcheck.errors import ClaimCheckError, ConfigError, GroundTruthError
from claimcheck.extract import LLMClient, extract_claims
from claimcheck.format import render_json
from claimcheck.ground_truth import load_ground_truth
from claimcheck.llm import DEFAULT_BASE_URL, LLMConfig, OpenAICompatibleClient
from claimcheck.readme import load_readme
from claimcheck.scan import build_report, project_name, repo_root_for
from claimcheck.verdict_score import VerdictScore, score_verdicts

NO_API_KEY = (
    "No API key is set. Export CLAIMCHECK_API_KEY or OPENAI_API_KEY. "
    "This command does not call a model without a key."
)


class RecordingClient:
    """Forwards chat calls and keeps each assistant message in order."""

    def __init__(self, inner: LLMClient) -> None:
        self._inner = inner
        self.responses: list[str] = []

    def complete(self, *, system: str, user: str) -> str:
        raw = self._inner.complete(system=system, user=user)
        self.responses.append(raw)
        return raw


def main(
    argv: list[str] | None = None,
    *,
    client: LLMClient | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    """CLI entry. Returns a process status and does not call sys.exit."""
    parser = _parser()
    args = parser.parse_args(argv)
    settings = os.environ if env is None else env
    try:
        if client is None:
            client = OpenAICompatibleClient(live_config(settings))
        return run_live(
            Path(args.repo),
            Path(args.ground_truth),
            client,
            output_dir=args.output_dir,
            replay_out=args.replay_out,
            max_attempts=args.max_attempts,
        )
    except ConfigError as exc:
        print(f"run_live: {exc}", file=sys.stderr)
        return 2
    except GroundTruthError as exc:
        print(f"run_live: {exc}", file=sys.stderr)
        return 2
    except ClaimCheckError as exc:
        print(f"run_live: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"run_live: {exc}", file=sys.stderr)
        return 2


def run_live(
    repo: Path,
    ground_truth: Path,
    client: LLMClient,
    *,
    output_dir: Path,
    replay_out: Path | None = None,
    max_attempts: int = 3,
) -> int:
    """Extract, judge, save the raw responses, and print extraction and verdict scores."""
    if max_attempts < 1:
        raise ConfigError("--max-attempts must be at least 1")
    document = load_readme(repo)
    recorder = RecordingClient(client)
    extraction = extract_claims(document, recorder, max_attempts=max_attempts)
    report = build_report(
        document,
        recorder,
        repo_root=repo_root_for(repo if repo.is_dir() else document.path),
        project=project_name(document),
        max_attempts=max_attempts,
        extraction=extraction,
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    extraction_path = output_dir / "extraction.json"
    report_path = output_dir / "report.json"
    extraction_path.write_text(extraction.model_dump_json(indent=2) + "\n", encoding="utf-8")
    report_path.write_text(render_json(report), encoding="utf-8")
    destination = replay_out if replay_out is not None else output_dir / "replay.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {"responses": recorder.responses}
    destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    verdict_score = score_verdicts(load_ground_truth(ground_truth).cases, report)

    print(f"Saved replay to {destination}.")
    print(f"Saved extraction to {extraction_path}.")
    print(f"Saved report to {report_path}.")
    print(
        "Scored by eval/score_extraction.py and eval/score_verdicts.py. "
        "The figures below are this run. This command does not write them into the README."
    )
    print()
    code = _print_scripts(ground_truth, extraction_path, report_path)
    print(_format_table(verdict_score))
    return code


def live_config(env: Mapping[str, str]) -> LLMConfig:
    """Build a client config. A missing or blank API key raises ConfigError."""
    key = api_key_from_env(env)
    if key is None:
        raise ConfigError(NO_API_KEY)
    model = (env.get("CLAIMCHECK_MODEL") or env.get("OPENAI_MODEL") or "").strip()
    if not model:
        raise ConfigError(
            "Set CLAIMCHECK_MODEL (or OPENAI_MODEL) to the model name. "
            "ClaimCheck does not pick a default model."
        )
    base_url = (
        env.get("CLAIMCHECK_BASE_URL") or env.get("OPENAI_BASE_URL") or DEFAULT_BASE_URL
    ).strip()
    if not base_url:
        raise ConfigError("CLAIMCHECK_BASE_URL is empty")
    timeout_raw = env.get("CLAIMCHECK_TIMEOUT", "60").strip()
    try:
        timeout = float(timeout_raw)
    except ValueError as exc:
        raise ConfigError(f"CLAIMCHECK_TIMEOUT must be a number, got {timeout_raw!r}") from exc
    if timeout <= 0:
        raise ConfigError("CLAIMCHECK_TIMEOUT must be greater than 0")
    return LLMConfig(base_url=base_url, model=model, api_key=key, timeout=timeout)


def api_key_from_env(env: Mapping[str, str]) -> str | None:
    """Return the first non-blank key, or None when both names are missing or blank."""
    for name in ("CLAIMCHECK_API_KEY", "OPENAI_API_KEY"):
        value = env.get(name)
        if value is not None and value.strip():
            return value.strip()
    return None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eval/run_live.py",
        description=(
            "Extract and scan with the configured model, save the raw responses "
            "as a replay file, then print extraction and verdict scores."
        ),
    )
    parser.add_argument("repo", help="README or directory to scan")
    parser.add_argument("ground_truth", help="Hand-labeled JSON file")
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Directory for extraction.json and report.json",
    )
    parser.add_argument(
        "--replay-out",
        type=Path,
        default=None,
        help="Where to write the replay file (default: OUTPUT_DIR/replay.json)",
    )
    parser.add_argument("--max-attempts", type=int, default=3)
    return parser


def _print_scripts(ground_truth: Path, extraction_path: Path, report_path: Path) -> int:
    root = Path(__file__).resolve().parents[1]
    scripts = (
        (root / "eval" / "score_extraction.py", [str(ground_truth), str(extraction_path)]),
        (root / "eval" / "score_verdicts.py", [str(ground_truth), str(report_path)]),
    )
    status = 0
    for script, args in scripts:
        if not script.is_file():
            print(f"run_live: missing scorer {script}", file=sys.stderr)
            return 2
        completed = subprocess.run(
            [sys.executable, str(script), *args],
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.stdout:
            sys.stdout.write(completed.stdout)
            if not completed.stdout.endswith("\n"):
                sys.stdout.write("\n")
        if completed.returncode != 0:
            if completed.stderr:
                sys.stderr.write(completed.stderr)
            if status == 0:
                status = completed.returncode
    return status


def _format_table(result: VerdictScore) -> str:
    headers = ("id", "issue_severity", "expected_label", "predicted_label")
    body: list[tuple[str, str, str, str]] = []
    for row in result.rows:
        predicted = "unmatched" if row.predicted_label is None else row.predicted_label.value
        body.append((row.id, row.issue_severity, row.expected_label.value, predicted))
    widths = [len(header) for header in headers]
    for cells in body:
        for index, cell in enumerate(cells):
            widths[index] = max(widths[index], len(cell))

    def line(cells: tuple[str, ...] | tuple[str, str, str, str]) -> str:
        return " | ".join(cell.ljust(widths[index]) for index, cell in enumerate(cells))

    rule = "-+-".join("-" * width for width in widths)
    rows = [line(headers), rule, *(line(cells) for cells in body)]
    return "Verdict table\n" + "\n".join(rows)
