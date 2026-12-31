"""Fast CPU inference wrapper for the trained RoomPulse Habit Predictor."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from roompulse.ml.features import extract_feature_vector, top_contributions_from_weights
from roompulse.ml.train_eval import predict_from_artifact, run_training_and_evaluation
from roompulse.schemas import HabitPrediction


class HabitPredictor:
    """Loads portable JSON model artifact and predicts notification priority in <1 ms on CPU."""

    def __init__(self, artifacts_dir: Path = Path("artifacts"), data_dir: Path = Path("data")) -> None:
        self.artifacts_dir = artifacts_dir
        self.data_dir = data_dir
        self.model_path = artifacts_dir / "habit_model.json"
        self.report_path = artifacts_dir / "eval_report.json"
        self._artifact: dict[str, Any] = self._load_or_train()

    def _load_or_train(self) -> dict[str, Any]:
        if not self.model_path.is_file():
            run_training_and_evaluation(
                dataset_path=self.data_dir / "synthetic_habits.csv",
                artifacts_dir=self.artifacts_dir,
            )
        return json.loads(self.model_path.read_text(encoding="utf-8"))

    @property
    def model_name(self) -> str:
        name = str(self._artifact.get("selected_name", self._artifact.get("model_type", "habit_model")))
        engine = str(self._artifact.get("engine", ""))
        return f"{name} ({engine})" if engine else name

    def get_eval_report(self) -> dict[str, Any]:
        if not self.report_path.is_file():
            return run_training_and_evaluation(
                dataset_path=self.data_dir / "synthetic_habits.csv",
                artifacts_dir=self.artifacts_dir,
            )
        return json.loads(self.report_path.read_text(encoding="utf-8"))

    def predict(self, record: dict[str, Any]) -> HabitPrediction:
        t0 = time.perf_counter()
        vec = extract_feature_vector(record)
        prob = predict_from_artifact(self._artifact, vec)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        weights = [float(w) for w in self._artifact.get("weights", [0.0] * len(vec))]
        reasons = top_contributions_from_weights(vec, weights, top_k=3)

        # Map probability to ntfy priority 1..5 cleanly
        if prob >= 0.80:
            priority = 5
        elif prob >= 0.62:
            priority = 4
        elif prob >= 0.45:
            priority = 3
        elif prob >= 0.28:
            priority = 2
        else:
            priority = 1

        return HabitPrediction(
            should_notify_high_priority=prob >= 0.50,
            probability=round(prob, 4),
            recommended_ntfy_priority=priority,
            model_name=self.model_name,
            inference_ms=round(elapsed_ms, 4),
            reasons=reasons,
        )
