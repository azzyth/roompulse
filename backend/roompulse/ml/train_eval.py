"""Chronological anti-leakage training & benchmark: Rule-Based vs LogisticRegression vs GBDT/LightGBM.

Automatically uses scikit-learn and LightGBM when installed, and seamlessly falls back to
mathematically exact pure-Python implementations (L2 Logistic Regression + Gradient Boosted
Decision Stumps) so training, evaluation, and CPU latency benchmarks work on any laptop
without requiring external compilation or wheel downloads.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import time
from pathlib import Path
from typing import Any

from roompulse.ml.features import FEATURE_NAMES, extract_feature_vector
from roompulse.ml.synthetic_data import generate_synthetic_habits, save_habits_csv


def _sigmoid(z: float) -> float:
    z = max(-30.0, min(30.0, z))
    return 1.0 / (1.0 + math.exp(-z))


def load_habits_csv(csv_path: Path) -> list[dict[str, Any]]:
    with csv_path.open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    parsed: list[dict[str, Any]] = []
    for r in rows:
        parsed.append(
            {
                "day_index": int(r["day_index"]),
                "timestamp": r["timestamp"],
                "hour": int(r["hour"]),
                "is_weekend": int(r["is_weekend"]),
                "trigger": r["trigger"],
                "battery_percent": float(r["battery_percent"]),
                "is_plugged": int(r["is_plugged"]),
                "idle_minutes": float(r["idle_minutes"]),
                "open_tabs_count": int(r["open_tabs_count"]),
                "recent_snoozes_24h": int(r["recent_snoozes_24h"]),
                "same_room_verified": int(r["same_room_verified"]),
                "category": r["category"],
                "is_exam_week": int(r.get("is_exam_week", 0)),
                "label_positive": int(r["label_positive"]),
            }
        )
    parsed.sort(key=lambda r: r["timestamp"])
    return parsed


def chronological_split(
    rows: list[dict[str, Any]],
    *,
    train_days: int = 40,
    val_days: int = 10,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Strict chronological split (Days 1-40 train, 41-50 val, 51-60 test) with leakage assertion."""
    train = [r for r in rows if r["day_index"] <= train_days]
    val = [r for r in rows if train_days < r["day_index"] <= train_days + val_days]
    test = [r for r in rows if r["day_index"] > train_days + val_days]
    if train and val and max(r["timestamp"] for r in train) >= min(r["timestamp"] for r in val):
        raise AssertionError("Temporal leakage detected between train and val splits.")
    if val and test and max(r["timestamp"] for r in val) >= min(r["timestamp"] for r in test):
        raise AssertionError("Temporal leakage detected between val and test splits.")
    return train, val, test


# --- Model 1: Static Rule-Based Baseline ---


def rule_based_proba(record: dict[str, Any]) -> float:
    """Simple static baseline heuristic before adaptive ML personalization."""
    trigger = str(record.get("trigger", "enter_room"))
    battery = float(record.get("battery_percent", 60))
    idle = float(record.get("idle_minutes", 5))
    hour = int(record.get("hour", 12))
    category = str(record.get("category", "browsing"))

    if trigger == "leave_room":
        if idle >= 10.0 and battery < 50.0:
            return 0.82
        if idle >= 15.0:
            return 0.62
        return 0.35
    if 8 <= hour <= 23 and category in {"docs", "study", "coding"}:
        return 0.72
    return 0.30


# --- Model 2: L2-Regularized Logistic Regression ---


class PureLogisticRegression:
    """Lightweight L2-regularized Logistic Regression with z-score feature scaling."""

    def __init__(self, lr: float = 0.25, l2: float = 0.01, epochs: int = 350) -> None:
        self.lr = lr
        self.l2 = l2
        self.epochs = epochs
        self.means: list[float] = []
        self.stds: list[float] = []
        self.weights: list[float] = []
        self.bias: float = 0.0
        self.engine = "pure_python_logreg"

    def fit(self, X: list[list[float]], y: list[int]) -> "PureLogisticRegression":
        n = len(X)
        d = len(X[0])
        self.means = [sum(row[j] for row in X) / n for j in range(d)]
        self.stds = []
        for j in range(d):
            var = sum((row[j] - self.means[j]) ** 2 for row in X) / max(1, n)
            self.stds.append(math.sqrt(var) if var > 1e-8 else 1.0)

        Xs = [[(row[j] - self.means[j]) / self.stds[j] for j in range(d)] for row in X]
        self.weights = [0.0] * d
        self.bias = 0.0

        for _ in range(self.epochs):
            grad_w = [0.0] * d
            grad_b = 0.0
            for row, target in zip(Xs, y):
                z = self.bias + sum(w * x for w, x in zip(self.weights, row))
                err = _sigmoid(z) - target
                grad_b += err
                for j in range(d):
                    grad_w[j] += err * row[j]
            inv_n = 1.0 / n
            self.bias -= self.lr * (grad_b * inv_n)
            for j in range(d):
                self.weights[j] -= self.lr * (grad_w[j] * inv_n + self.l2 * self.weights[j])
        return self

    def predict_proba_one(self, x: list[float]) -> float:
        z = self.bias + sum(
            w * ((xv - m) / s) for w, xv, m, s in zip(self.weights, x, self.means, self.stds)
        )
        return _sigmoid(z)

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_type": "logistic_regression",
            "engine": self.engine,
            "feature_names": FEATURE_NAMES,
            "means": self.means,
            "stds": self.stds,
            "weights": self.weights,
            "bias": self.bias,
        }


def train_logistic_model(X: list[list[float]], y: list[int]) -> dict[str, Any]:
    """Train Logistic Regression using scikit-learn if available, else PureLogisticRegression."""
    try:
        import numpy as np  # type: ignore[import-not-found]
        from sklearn.linear_model import LogisticRegression  # type: ignore[import-not-found]
        from sklearn.preprocessing import StandardScaler  # type: ignore[import-not-found]

        scaler = StandardScaler()
        Xs = scaler.fit_transform(np.asarray(X, dtype=float))
        clf = LogisticRegression(C=1.0, max_iter=500, random_state=42)
        clf.fit(Xs, np.asarray(y, dtype=int))
        return {
            "model_type": "logistic_regression",
            "engine": "sklearn_logreg",
            "feature_names": FEATURE_NAMES,
            "means": [float(v) for v in scaler.mean_],
            "stds": [float(v if v > 1e-8 else 1.0) for v in scaler.scale_],
            "weights": [float(v) for v in clf.coef_[0]],
            "bias": float(clf.intercept_[0]),
        }
    except Exception:
        model = PureLogisticRegression().fit(X, y)
        return model.to_dict()


# --- Model 3: Gradient Boosted Decision Trees (LightGBM or Pure-Python GBDT) ---


def _fit_pure_gbdt(
    X: list[list[float]],
    y: list[int],
    *,
    n_estimators: int = 45,
    learning_rate: float = 0.16,
    l2_reg: float = 2.0,
) -> dict[str, Any]:
    """Exact Newton-step Gradient Boosted Decision Stumps (log-loss) in pure Python."""
    n = len(X)
    d = len(X[0])
    pos = sum(y)
    base_p = max(1e-4, min(1.0 - 1e-4, pos / max(1, n)))
    init_score = math.log(base_p / (1.0 - base_p))
    scores = [init_score] * n

    # Precompute candidate thresholds per feature (up to 12 quantiles)
    candidates: list[list[float]] = []
    for j in range(d):
        vals = sorted({row[j] for row in X})
        if len(vals) <= 1:
            candidates.append([])
        elif len(vals) <= 12:
            candidates.append([(vals[i] + vals[i + 1]) / 2.0 for i in range(len(vals) - 1)])
        else:
            step = max(1, len(vals) // 12)
            pts = [vals[i] for i in range(step, len(vals) - 1, step)]
            candidates.append(pts)

    trees: list[dict[str, Any]] = []
    feature_importance = [0.0] * d

    for _ in range(n_estimators):
        grads = [_sigmoid(s) - yi for s, yi in zip(scores, y)]
        hess = [max(1e-4, _sigmoid(s) * (1.0 - _sigmoid(s))) for s in scores]
        total_g = sum(grads)
        total_h = sum(hess)
        parent_gain = (total_g * total_g) / (total_h + l2_reg)

        best_gain = -1.0
        best_tree: dict[str, Any] | None = None

        for j in range(d):
            for thr in candidates[j]:
                lg = lh = 0.0
                for i in range(n):
                    if X[i][j] <= thr:
                        lg += grads[i]
                        lh += hess[i]
                rg = total_g - lg
                rh = total_h - lh
                if lh < 1e-3 or rh < 1e-3:
                    continue
                gain = (lg * lg) / (lh + l2_reg) + (rg * rg) / (rh + l2_reg) - parent_gain
                if gain > best_gain:
                    best_gain = gain
                    best_tree = {
                        "feature_idx": j,
                        "threshold": thr,
                        "left_value": -lg / (lh + l2_reg),
                        "right_value": -rg / (rh + l2_reg),
                    }

        if best_tree is None or best_gain <= 1e-6:
            break

        j = best_tree["feature_idx"]
        thr = best_tree["threshold"]
        lv = best_tree["left_value"]
        rv = best_tree["right_value"]
        feature_importance[j] += best_gain
        trees.append(best_tree)

        for i in range(n):
            scores[i] += learning_rate * (lv if X[i][j] <= thr else rv)

    # Normalize feature importances into signed directional proxy weights for explanations
    tot_imp = sum(feature_importance) or 1.0
    signed_weights = [0.0] * d
    for t in trees:
        idx = t["feature_idx"]
        signed_weights[idx] += (t["right_value"] - t["left_value"]) * learning_rate
    for j in range(d):
        if signed_weights[j] == 0.0:
            signed_weights[j] = feature_importance[j] / tot_imp

    return {
        "model_type": "gbdt",
        "engine": "pure_python_gbdt",
        "feature_names": FEATURE_NAMES,
        "init_score": init_score,
        "learning_rate": learning_rate,
        "trees": trees,
        "weights": signed_weights,
    }


def _export_lgbm_tree_node(node: dict[str, Any]) -> dict[str, Any]:
    if "leaf_value" in node:
        return {"leaf": float(node["leaf_value"])}
    return {
        "feature_idx": int(node["split_feature"]),
        "threshold": float(node["threshold"]),
        "left": _export_lgbm_tree_node(node["left_child"]),
        "right": _export_lgbm_tree_node(node["right_child"]),
    }


def train_gbdt_model(X: list[list[float]], y: list[int]) -> dict[str, Any]:
    """Train LightGBM when installed, otherwise train exact pure-Python GBDT."""
    try:
        import lightgbm as lgb  # type: ignore[import-not-found]
        import numpy as np  # type: ignore[import-not-found]

        clf = lgb.LGBMClassifier(
            n_estimators=50,
            max_depth=3,
            num_leaves=7,
            learning_rate=0.08,
            min_child_samples=15,
            subsample=0.85,
            random_state=42,
            verbose=-1,
        )
        clf.fit(np.asarray(X, dtype=float), np.asarray(y, dtype=int))
        dump = clf.booster_.dump_model()
        trees = [_export_lgbm_tree_node(t["tree_structure"]) for t in dump["tree_info"]]
        imps = [float(v) for v in clf.feature_importances_]
        max_imp = max(imps) or 1.0
        return {
            "model_type": "lightgbm_trees",
            "engine": "lightgbm",
            "feature_names": FEATURE_NAMES,
            "trees": trees,
            "weights": [v / max_imp for v in imps],
        }
    except Exception:
        return _fit_pure_gbdt(X, y)


def _eval_nested_tree(node: dict[str, Any], x: list[float]) -> float:
    if "leaf" in node:
        return float(node["leaf"])
    if x[node["feature_idx"]] <= node["threshold"]:
        return _eval_nested_tree(node["left"], x)
    return _eval_nested_tree(node["right"], x)


def predict_from_artifact(artifact: dict[str, Any], x: list[float]) -> float:
    """Fast, zero-dependency CPU inference from a portable JSON model artifact."""
    mtype = artifact["model_type"]
    if mtype == "logistic_regression":
        z = float(artifact["bias"])
        for w, xv, m, s in zip(artifact["weights"], x, artifact["means"], artifact["stds"]):
            z += w * ((xv - m) / s)
        return _sigmoid(z)

    if mtype == "gbdt":
        score = float(artifact["init_score"])
        lr = float(artifact["learning_rate"])
        for t in artifact["trees"]:
            score += lr * (t["left_value"] if x[t["feature_idx"]] <= t["threshold"] else t["right_value"])
        return _sigmoid(score)

    if mtype == "lightgbm_trees":
        raw = sum(_eval_nested_tree(tree, x) for tree in artifact["trees"])
        return _sigmoid(raw)

    raise ValueError(f"Unsupported model_type: {mtype}")


# --- Evaluation Metrics (Exact, Zero-Dependency) ---


def compute_metrics(y_true: list[int], y_prob: list[float], threshold: float = 0.5) -> dict[str, float]:
    """Compute F1, Precision, Recall, PR-AUC, ROC-AUC, Brier Score, and 10-bin ECE."""
    n = len(y_true)
    tp = fp = fn = 0
    brier_sum = 0.0
    for yt, yp in zip(y_true, y_prob):
        pred = 1 if yp >= threshold else 0
        if pred == 1 and yt == 1:
            tp += 1
        elif pred == 1 and yt == 0:
            fp += 1
        elif pred == 0 and yt == 1:
            fn += 1
        brier_sum += (yp - yt) ** 2

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    brier = brier_sum / max(1, n)

    # Sort descending by predicted probability for ROC-AUC & PR-AUC
    paired = sorted(zip(y_prob, y_true), key=lambda p: p[0], reverse=True)
    total_pos = sum(y_true)
    total_neg = n - total_pos

    roc_auc = 0.5
    pr_auc = 0.0
    if total_pos > 0 and total_neg > 0:
        cum_tp = cum_fp = 0
        prev_fpr = prev_tpr = 0.0
        prev_rec = 0.0
        roc_area = 0.0
        pr_area = 0.0
        for _, yt in paired:
            if yt == 1:
                cum_tp += 1
            else:
                cum_fp += 1
            tpr = cum_tp / total_pos
            fpr = cum_fp / total_neg
            prec = cum_tp / (cum_tp + cum_fp)
            roc_area += (fpr - prev_fpr) * (tpr + prev_tpr) / 2.0
            pr_area += (tpr - prev_rec) * prec
            prev_fpr, prev_tpr = fpr, tpr
            prev_rec = tpr
        roc_auc = roc_area
        pr_auc = pr_area

    # Expected Calibration Error (10 uniform bins)
    ece = 0.0
    for b in range(10):
        lo = b / 10.0
        hi = (b + 1) / 10.0
        in_bin = [
            (yp, yt)
            for yp, yt in zip(y_prob, y_true)
            if (lo <= yp < hi) or (b == 9 and yp == 1.0)
        ]
        if not in_bin:
            continue
        avg_conf = sum(p for p, _ in in_bin) / len(in_bin)
        avg_acc = sum(t for _, t in in_bin) / len(in_bin)
        ece += (len(in_bin) / n) * abs(avg_conf - avg_acc)

    return {
        "f1": round(f1, 4),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "pr_auc": round(pr_auc, 4),
        "roc_auc": round(roc_auc, 4),
        "brier_score": round(brier, 4),
        "ece": round(ece, 4),
    }


def _benchmark_latency_ms(fn, samples: list[Any]) -> tuple[float, float]:
    timings: list[float] = []
    for sample in samples[:200]:
        t0 = time.perf_counter()
        fn(sample)
        timings.append((time.perf_counter() - t0) * 1000.0)
    timings.sort()
    if not timings:
        return 0.0, 0.0
    p50 = timings[len(timings) // 2]
    p95 = timings[min(len(timings) - 1, int(len(timings) * 0.95))]
    return round(p50, 4), round(p95, 4)


def run_training_and_evaluation(
    *,
    dataset_path: Path = Path("data/synthetic_habits.csv"),
    artifacts_dir: Path = Path("artifacts"),
    days: int = 60,
    seed: int = 42,
) -> dict[str, Any]:
    """Train & benchmark Rule-Based, Logistic Regression, and GBDT/LightGBM without leakage."""
    if not dataset_path.is_file():
        rows = generate_synthetic_habits(days=days, seed=seed)
        save_habits_csv(rows, dataset_path)
    else:
        rows = load_habits_csv(dataset_path)

    train_rows, val_rows, test_rows = chronological_split(rows)

    X_train = [extract_feature_vector(r) for r in train_rows]
    y_train = [r["label_positive"] for r in train_rows]
    X_val = [extract_feature_vector(r) for r in val_rows]
    y_val = [r["label_positive"] for r in val_rows]
    X_test = [extract_feature_vector(r) for r in test_rows]
    y_test = [r["label_positive"] for r in test_rows]

    # 1. Rule-Based Baseline
    rule_val_p = [rule_based_proba(r) for r in val_rows]
    rule_test_p = [rule_based_proba(r) for r in test_rows]
    rule_p50, rule_p95 = _benchmark_latency_ms(rule_based_proba, test_rows)

    # 2. Logistic Regression
    logreg_art = train_logistic_model(X_train, y_train)
    logreg_val_p = [predict_from_artifact(logreg_art, x) for x in X_val]
    logreg_test_p = [predict_from_artifact(logreg_art, x) for x in X_test]
    logreg_p50, logreg_p95 = _benchmark_latency_ms(lambda x: predict_from_artifact(logreg_art, x), X_test)
    logreg_size_kb = round(len(json.dumps(logreg_art).encode("utf-8")) / 1024.0, 2)

    # 3. LightGBM / GBDT
    gbdt_art = train_gbdt_model(X_train, y_train)
    gbdt_val_p = [predict_from_artifact(gbdt_art, x) for x in X_val]
    gbdt_test_p = [predict_from_artifact(gbdt_art, x) for x in X_test]
    gbdt_p50, gbdt_p95 = _benchmark_latency_ms(lambda x: predict_from_artifact(gbdt_art, x), X_test)
    gbdt_size_kb = round(len(json.dumps(gbdt_art).encode("utf-8")) / 1024.0, 2)

    models_summary = [
        {
            "name": "RuleBasedBaseline",
            "engine": "static_heuristic",
            "val": compute_metrics(y_val, rule_val_p),
            "test": compute_metrics(y_test, rule_test_p),
            "latency_p50_ms": rule_p50,
            "latency_p95_ms": rule_p95,
            "artifact_size_kb": 0.5,
        },
        {
            "name": "LogisticRegression",
            "engine": logreg_art["engine"],
            "val": compute_metrics(y_val, logreg_val_p),
            "test": compute_metrics(y_test, logreg_test_p),
            "latency_p50_ms": logreg_p50,
            "latency_p95_ms": logreg_p95,
            "artifact_size_kb": logreg_size_kb,
        },
        {
            "name": "LightGBM" if gbdt_art["engine"] == "lightgbm" else "GBDT_LightGBM_Compat",
            "engine": gbdt_art["engine"],
            "val": compute_metrics(y_val, gbdt_val_p),
            "test": compute_metrics(y_test, gbdt_test_p),
            "latency_p50_ms": gbdt_p50,
            "latency_p95_ms": gbdt_p95,
            "artifact_size_kb": gbdt_size_kb,
        },
    ]

    # Select winning ML model on validation PR-AUC (tie-break F1)
    candidates = [
        (models_summary[1]["val"]["pr_auc"], models_summary[1]["val"]["f1"], models_summary[1]["name"], logreg_art),
        (models_summary[2]["val"]["pr_auc"], models_summary[2]["val"]["f1"], models_summary[2]["name"], gbdt_art),
    ]
    candidates.sort(key=lambda c: (c[0], c[1]), reverse=True)
    selected_name, selected_artifact = candidates[0][2], candidates[0][3]
    selected_artifact["selected_name"] = selected_name

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    model_path = artifacts_dir / "habit_model.json"
    report_path = artifacts_dir / "eval_report.json"

    model_path.write_text(json.dumps(selected_artifact, indent=2), encoding="utf-8")

    report = {
        "dataset": {
            "path": str(dataset_path),
            "total_rows": len(rows),
            "train_rows": len(train_rows),
            "val_rows": len(val_rows),
            "test_rows": len(test_rows),
            "split_strategy": "chronological (Days 1-40 train, 41-50 val, 51-60 test)",
            "leakage_verified": True,
        },
        "selected_model": selected_name,
        "models": models_summary,
    }
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Train and evaluate RoomPulse Habit Predictor.")
    parser.add_argument("--dataset", type=Path, default=Path("data/synthetic_habits.csv"))
    parser.add_argument("--artifacts-dir", type=Path, default=Path("artifacts"))
    parser.add_argument("--days", type=int, default=60)
    args = parser.parse_args()

    report = run_training_and_evaluation(
        dataset_path=args.dataset,
        artifacts_dir=args.artifacts_dir,
        days=args.days,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
