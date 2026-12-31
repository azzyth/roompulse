"""Tests for anti-leakage chronological split, ML benchmark report, and CPU inference latency."""

from __future__ import annotations

from pathlib import Path

from roompulse.ml.predictor import HabitPredictor
from roompulse.ml.synthetic_data import generate_synthetic_habits, save_habits_csv
from roompulse.ml.train_eval import chronological_split, run_training_and_evaluation


def test_chronological_split_has_zero_leakage() -> None:
    rows = generate_synthetic_habits(days=60, seed=7)
    train, val, test = chronological_split(rows)
    assert len(train) > 0 and len(val) > 0 and len(test) > 0
    assert max(r["timestamp"] for r in train) < min(r["timestamp"] for r in val)
    assert max(r["timestamp"] for r in val) < min(r["timestamp"] for r in test)


def test_training_report_and_fast_cpu_inference(tmp_path: Path) -> None:
    csv_path = tmp_path / "habits.csv"
    artifacts_dir = tmp_path / "artifacts"
    save_habits_csv(generate_synthetic_habits(days=60, seed=42), csv_path)

    report = run_training_and_evaluation(dataset_path=csv_path, artifacts_dir=artifacts_dir)
    assert report["dataset"]["leakage_verified"] is True
    assert len(report["models"]) == 3
    for model in report["models"]:
        assert 0.0 <= model["test"]["pr_auc"] <= 1.0
        assert 0.0 <= model["test"]["brier_score"] <= 1.0
        assert model["latency_p95_ms"] < 20.0

    predictor = HabitPredictor(artifacts_dir=artifacts_dir, data_dir=tmp_path)
    pred = predictor.predict(
        {
            "hour": 21,
            "is_weekend": 0,
            "trigger": "leave_room",
            "battery_percent": 22,
            "is_plugged": 0,
            "idle_minutes": 18,
            "open_tabs_count": 9,
            "recent_snoozes_24h": 0,
            "same_room_verified": 0,
            "category": "docs",
        }
    )
    assert 0.0 <= pred.probability <= 1.0
    assert 1 <= pred.recommended_ntfy_priority <= 5
    assert pred.inference_ms < 20.0
    assert len(pred.reasons) > 0
