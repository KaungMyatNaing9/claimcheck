"""Live eval command. The model client is fake. No network and no API key."""

import hashlib
import json
from pathlib import Path

from claimcheck.live_eval import NO_API_KEY, api_key_from_env, live_config, main

QUOTE = "The widget function returns a widget."


class FakeClient:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.calls = 0

    def complete(self, *, system: str, user: str) -> str:
        self.calls += 1
        if not self.responses:
            raise AssertionError("live eval called the model more times than the fake allows")
        return self.responses.pop(0)


def test_missing_api_key_exits_before_calling_a_model(capsys) -> None:
    code = main(["unused-repo", "unused-gold", "--output-dir", "unused-out"], env={})
    assert code == 2
    err = capsys.readouterr().err
    assert "No API key is set" in err
    assert "CLAIMCHECK_API_KEY" in err
    assert "OPENAI_API_KEY" in err
    assert NO_API_KEY in err
    assert api_key_from_env({}) is None
    assert api_key_from_env({"CLAIMCHECK_API_KEY": "  ", "OPENAI_API_KEY": ""}) is None


def test_a_key_without_a_model_does_not_call_out(capsys) -> None:
    code = main(
        ["unused-repo", "unused-gold", "--output-dir", "unused-out"],
        env={"CLAIMCHECK_API_KEY": "sk-test"},
    )
    assert code == 2
    err = capsys.readouterr().err
    assert "CLAIMCHECK_MODEL" in err
    assert "sk-test" not in err


def test_live_config_reads_either_key_name() -> None:
    claim = live_config(
        {
            "CLAIMCHECK_API_KEY": "sk-claim",
            "OPENAI_API_KEY": "sk-openai",
            "CLAIMCHECK_MODEL": "demo",
        }
    )
    assert claim.api_key == "sk-claim"
    assert claim.model == "demo"
    fallback = live_config({"OPENAI_API_KEY": "sk-openai", "OPENAI_MODEL": "gpt-test"})
    assert fallback.api_key == "sk-openai"
    assert fallback.model == "gpt-test"
    assert fallback.base_url == "https://api.openai.com/v1"


def test_fake_client_saves_a_replay_and_prints_the_score_table(tmp_path: Path, capsys) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    readme = repo / "README.md"
    readme.write_text(f"# Demo\n\n{QUOTE}\n", encoding="utf-8")
    (repo / "widget.py").write_text(
        'def widget() -> None:\n    """Return a widget."""\n    return None\n',
        encoding="utf-8",
    )
    digest = hashlib.sha256(readme.read_bytes()).hexdigest()
    gold_path = tmp_path / "gold.json"
    gold_path.write_text(_gold(digest), encoding="utf-8")
    extraction = json.dumps(
        {
            "claims": [
                {
                    "text": QUOTE,
                    "kind": "feature",
                    "quote": QUOTE,
                    "line": 3,
                    "checkable": True,
                    "skip_reason": None,
                }
            ]
        }
    )
    verdict = json.dumps(
        {
            "label": "supported",
            "citations": ["widget.py:1"],
            "rationale": "widget is defined and its docstring says it returns a widget.",
        }
    )
    fake = FakeClient([extraction, verdict])
    output = tmp_path / "out"
    replay = output / "replay.json"
    code = main(
        [
            str(repo),
            str(gold_path),
            "--output-dir",
            str(output),
            "--replay-out",
            str(replay),
        ],
        client=fake,
        env={},
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert fake.calls == 2
    assert fake.responses == []
    saved = json.loads(replay.read_text(encoding="utf-8"))
    assert saved["responses"] == [extraction, verdict]
    assert "Extraction recall:" in captured.out
    assert "Strict rows:" in captured.out
    assert "Verdict table" in captured.out
    assert "widget-returns" in captured.out
    assert "expected_label" in captured.out
    assert "supported" in captured.out
    assert "sk-" not in captured.out
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert report["verdicts"][0]["label"] == "supported"


def _gold(digest: str) -> str:
    payload = {
        "schema_version": 1,
        "dataset": "widget-synthetic",
        "synthetic": True,
        "inclusion_rule": "The one checkable sentence in this temporary README.",
        "label_mapping": {"function is implemented": "supported"},
        "provenance": "Synthetic temporary fixture for the live-eval test.",
        "repo": "widget",
        "branch": "local",
        "commit": "local",
        "commit_committed_at": "local",
        "commit_selection": "Temporary files created by the test.",
        "issue_url": "README.md",
        "issue_created_at": "local",
        "readme_sha256": digest,
        "cases": [
            {
                "id": "widget-returns",
                "repo": "widget",
                "branch": "local",
                "commit": "local",
                "claim_text": QUOTE,
                "issue_claim": QUOTE,
                "expected_label": "supported",
                "issue_severity": "function is implemented",
                "label_mapping_note": "The test file defines widget.",
                "mapping_is_coarse": False,
                "evidence_notes": "widget.py defines widget.",
                "readme_path": "README.md",
                "readme_line": 3,
                "readme_line_end": 3,
                "readme_quote": QUOTE,
                "also_readme_lines": [],
                "match_texts": [],
                "sources": [
                    {
                        "kind": "fixture",
                        "url": "README.md",
                        "author": "synthetic",
                        "note": "Synthetic test fixture.",
                    }
                ],
            }
        ],
    }
    return json.dumps(payload)
