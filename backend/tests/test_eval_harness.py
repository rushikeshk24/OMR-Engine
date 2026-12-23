from pathlib import Path

from agents.retrieval.schemas import RawAnswerPayload

from scripts.run_eval import run_evaluation


def test_raw_answer_payload_coerces_null_lists_from_small_models() -> None:
    parsed = RawAnswerPayload.model_validate(
        {
            "answer": "Selected Stripe Billing.",
            "confidence": None,
            "key_findings": None,
            "supporting_decision_ids": "dec-1",
            "cited_evidence": None,
            "limitations": None,
            "insufficient_evidence": None,
        }
    )
    assert parsed.key_findings == []
    assert parsed.supporting_decision_ids == ["dec-1"]
    assert parsed.cited_evidence == []
    assert parsed.limitations == []
    assert parsed.confidence == 0.5
    assert parsed.insufficient_evidence is False


def test_golden_evaluation_harness_and_zero_acl_leakage(tmp_path: Path) -> None:
    report_file = tmp_path / "eval-report.md"
    summary = run_evaluation(report_path=report_file)

    assert summary["threads_total"] == 50
    assert summary["queries_total"] == 20
    assert summary["acl_leakage_count"] == 0
    assert summary["extraction_f1"] >= 0.85
    assert summary["citation_precision"] >= 0.90
    assert summary["faithfulness"] >= 0.90
    assert summary["query_pass_count"] == 20
    assert report_file.exists()
    assert "ACL Leakage Count" in report_file.read_text(encoding="utf-8")
