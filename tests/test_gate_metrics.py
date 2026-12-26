"""Quality gates must distinguish minimum rates from maximum error counts."""

import json
import sys
from dataclasses import asdict
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from code_review_eval.async_eval import FakeAsyncBackend
from code_review_eval.cli import main
from code_review_eval.evaluate import evaluate_async
from code_review_eval.gate import QualityGate, detect_regression
from code_review_eval.schema import Defect, Sample


@pytest.mark.parametrize("metric", ["missed_critical_count", "false_positive_count", "failed"])
def test_error_counts_are_upper_bounds_in_gates_and_trends(metric):
    gate = QualityGate({metric: 1})
    for count in (0, 1, 2):
        result = gate.check({"demo": {metric: count}})
        assert result.passed == (count <= 1)
        assert result.checks[0]["operator"] == "<="
        change = detect_regression({metric: count}, {metric: 1}, metric)
        assert change["regressed"] == (count > 1)


def test_missing_error_count_is_not_a_perfect_score():
    result = QualityGate({"missed_critical_count": 0}).check({"demo": {"f1": 1.0}})
    assert result.exit_code == 1
    assert result.checks[0]["value"] is None


def test_harness_and_model_metrics_can_gate_the_same_run():
    samples = [Sample(id="one", title="", diff="a"), Sample(id="two", title="", diff="b")]
    result = evaluate_async(
        samples,
        {"demo": FakeAsyncBackend(['{"issues":[]}', "invalid"])},
        gate=QualityGate({"parse_rate": 0.5, "format_ok_rate": 1.0, "false_positive_count": 0}),
    )
    metrics = result["metrics_by_backend"]["demo"]
    assert metrics["parse_rate"] == metrics["format_ok_rate"] == 0.5
    assert metrics["failed"] == 0
    checks = result["gate_result"].checks
    assert [check["ok"] for check in checks] == [True, False, True]


def test_cli_preserves_existing_dataset_and_rejects_critical_miss(tmp_path, monkeypatch, capsys):
    sample = Sample(
        id="review",
        title="missing boundary check",
        diff="return items[i]",
        defects=[Defect("d1", "logic", "critical", "index out of bounds", "items.py:5")],
    )
    benchmark = tmp_path / "review.jsonl"
    original = json.dumps(asdict(sample)) + "\n"
    benchmark.write_text(original, encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "creh",
            "eval",
            "--benchmark",
            str(benchmark),
            "--runs-dir",
            str(tmp_path / "runs"),
            "--thresholds",
            '{"parse_rate": 1.0, "missed_critical_count": 0}',
        ],
    )
    with pytest.raises(SystemExit) as exc:
        main()
    assert benchmark.read_text(encoding="utf-8") == original
    assert exc.value.code == 1
    output = capsys.readouterr().out
    assert "[OK] offline-demo parse_rate=1.0 >= 1.0" in output
    assert "[FAIL] offline-demo missed_critical_count=1 <= 0" in output


def test_cli_skips_generation_when_explicitly_disabled(tmp_path, monkeypatch, capsys):
    benchmark = tmp_path / "absent.jsonl"
    args = ["creh", "eval", "--benchmark", str(benchmark), "--synthetic", "0"]
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    assert "找不到评测集" in capsys.readouterr().err
    assert not benchmark.exists()


def test_cli_rebuilds_only_on_explicit_request(tmp_path, monkeypatch):
    benchmark = tmp_path / "synthetic.jsonl"
    benchmark.write_text("original", encoding="utf-8")
    args = [
        "creh",
        "eval",
        "--benchmark",
        str(benchmark),
        "--runs-dir",
        str(tmp_path / "runs"),
        "--thresholds",
        '{"parse_rate": 1.0}',
        "--synthetic",
        "-1",
    ]
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    assert benchmark.read_text(encoding="utf-8") == "original"

    args[-1] = "3"
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 0
    assert len(benchmark.read_text(encoding="utf-8").splitlines()) == 3
