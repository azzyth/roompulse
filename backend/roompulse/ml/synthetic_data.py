"""Realistic 60-day Indonesian student habit dataset generator + ActivityWatch importer."""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from roompulse.collectors.activitywatch import ActivityWatchCollector
from roompulse.nlp.summarizer import classify_activity
from roompulse.schemas import SystemStatus, WindowEvent


CSV_COLUMNS = [
    "day_index",
    "timestamp",
    "hour",
    "is_weekend",
    "trigger",
    "battery_percent",
    "is_plugged",
    "idle_minutes",
    "open_tabs_count",
    "recent_snoozes_24h",
    "same_room_verified",
    "category",
    "is_exam_week",
    "label_positive",
]


def _sigmoid(z: float) -> float:
    z = max(-30.0, min(30.0, z))
    return 1.0 / (1.0 + math.exp(-z))


def generate_synthetic_habits(days: int = 60, seed: int = 42) -> list[dict[str, Any]]:
    """Generate 60 days of realistic Indonesian student kos laptop-phone proximity transitions."""
    rng = random.Random(seed)
    start_date = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
    rows: list[dict[str, Any]] = []

    for day in range(days):
        day_dt = start_date + timedelta(days=day)
        is_weekend = 1 if day_dt.weekday() >= 5 else 0
        # Simulate UTS (midterm) and UAS (finals) crunch periods
        is_exam_week = 1 if (24 <= day <= 31 or 51 <= day <= 57) else 0
        episodes_today = rng.randint(20, 28) if not is_weekend else rng.randint(15, 22)
        snoozes_today = 0

        # Sample chronologically sorted hours across the day
        hours = sorted(
            rng.choices(
                population=list(range(24)),
                weights=[
                    3, 2, 1, 1, 1, 1, 2, 4,
                    6, 7, 7, 6, 7, 8, 8, 8,
                    9, 9, 9, 10, 11, 11, 9, 6,
                ],
                k=episodes_today,
            )
        )

        for idx, hour in enumerate(hours):
            minute = rng.randint(0, 59)
            ts = day_dt.replace(hour=hour, minute=minute)
            trigger = "leave_room" if (idx % 2 == 1 and rng.random() < 0.78) else "enter_room"
            if rng.random() < 0.12:
                trigger = "leave_room" if trigger == "enter_room" else "enter_room"

            # Realistic category distribution by schedule & exam crunch
            if is_exam_week and 18 <= hour <= 23:
                category = rng.choices(
                    ["docs", "study", "coding", "browsing", "media", "gaming", "idle"],
                    weights=[34, 28, 22, 8, 4, 1, 3],
                )[0]
            elif is_weekend and hour >= 19:
                category = rng.choices(
                    ["docs", "study", "coding", "browsing", "media", "gaming", "idle"],
                    weights=[10, 10, 14, 14, 26, 18, 8],
                )[0]
            elif 8 <= hour <= 17:
                category = rng.choices(
                    ["docs", "study", "coding", "browsing", "media", "gaming", "idle"],
                    weights=[24, 24, 22, 14, 8, 2, 6],
                )[0]
            elif hour >= 23 or hour <= 4:
                category = rng.choices(
                    ["docs", "study", "coding", "browsing", "media", "gaming", "idle"],
                    weights=[18, 12, 18, 10, 22, 12, 8],
                )[0]
            else:
                category = rng.choices(
                    ["docs", "study", "coding", "browsing", "media", "gaming", "idle"],
                    weights=[22, 18, 22, 14, 14, 5, 5],
                )[0]

            is_plugged = 1 if rng.random() < (0.58 if hour >= 19 else 0.35) else 0
            battery = rng.randint(14, 96) if not is_plugged else rng.randint(45, 100)
            idle_min = (
                round(rng.uniform(4.0, 52.0), 1)
                if trigger == "leave_room"
                else round(rng.uniform(1.0, 38.0), 1)
            )
            open_tabs = (
                rng.randint(5, 22)
                if category in {"docs", "study", "coding"}
                else rng.randint(1, 9)
            )
            same_room = 1 if (trigger == "enter_room" and rng.random() < 0.65) else 0

            # Latent utility score representing whether the student genuinely finds a high-priority
            # notification helpful (resumes task or sleeps laptop) vs dismissing/snoozing it.
            logit = -0.75
            if trigger == "leave_room":
                logit += 0.95
                if battery <= 40 and not is_plugged:
                    logit += 1.65
                if idle_min >= 12.0:
                    logit += 0.90
                if is_plugged and idle_min < 8.0:
                    logit -= 1.05
            else:
                if category in {"docs", "study", "coding"}:
                    logit += 1.35
                if open_tabs >= 7:
                    logit += 0.55
                if same_room:
                    logit += 0.35
                if category in {"media", "gaming", "idle"}:
                    logit -= 1.25

            if is_exam_week and category in {"docs", "study", "coding"}:
                logit += 0.65
            if is_weekend and category in {"media", "gaming"}:
                logit -= 0.70
            if (hour >= 23 or hour <= 4) and trigger == "leave_room":
                logit += 0.75
            if (hour >= 23 or hour <= 4) and trigger == "enter_room" and category in {"media", "gaming"}:
                logit -= 0.85

            # Strong fatigue penalty when user has already snoozed multiple times today
            logit -= 0.58 * snoozes_today

            prob = _sigmoid(logit)
            label = 1 if rng.random() < prob else 0
            # Realistic human unpredictability (~7% label flip)
            if rng.random() < 0.07:
                label = 1 - label

            rows.append(
                {
                    "day_index": day + 1,
                    "timestamp": ts.isoformat(),
                    "hour": hour,
                    "is_weekend": is_weekend,
                    "trigger": trigger,
                    "battery_percent": battery,
                    "is_plugged": is_plugged,
                    "idle_minutes": idle_min,
                    "open_tabs_count": open_tabs,
                    "recent_snoozes_24h": snoozes_today,
                    "same_room_verified": same_room,
                    "category": category,
                    "is_exam_week": is_exam_week,
                    "label_positive": label,
                }
            )

            if label == 0 and rng.random() < 0.45:
                snoozes_today = min(5, snoozes_today + 1)

    rows.sort(key=lambda r: r["timestamp"])
    return rows


def save_habits_csv(rows: list[dict[str, Any]], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return output_path


def events_to_habit_rows(events: list[WindowEvent]) -> list[dict[str, Any]]:
    """Convert imported real ActivityWatch events into RoomPulse habit rows (unlabeled by default)."""
    rows: list[dict[str, Any]] = []
    if not events:
        return rows
    # Group into 20-minute windows
    chunk: list[WindowEvent] = []
    window_start = events[0].timestamp
    for ev in events:
        if (ev.timestamp - window_start).total_seconds() > 1200 and chunk:
            rows.append(_chunk_to_row(chunk, len(rows)))
            chunk = []
            window_start = ev.timestamp
        chunk.append(ev)
    if chunk:
        rows.append(_chunk_to_row(chunk, len(rows)))
    return rows


def _chunk_to_row(chunk: list[WindowEvent], idx: int) -> dict[str, Any]:
    ts = chunk[-1].timestamp
    status = SystemStatus(
        os_name="ActivityWatch Import",
        battery_percent=65,
        is_plugged=True,
        idle_seconds=int(sum(e.duration_sec for e in chunk if e.app.lower() == "afk")),
        active_app=chunk[-1].app,
        active_title=chunk[-1].title,
        open_tabs_count=len({e.title for e in chunk}),
        timestamp=ts,
    )
    category = classify_activity(chunk, status)
    return {
        "day_index": idx + 1,
        "timestamp": ts.isoformat(),
        "hour": ts.hour,
        "is_weekend": 1 if ts.weekday() >= 5 else 0,
        "trigger": "enter_room",
        "battery_percent": status.battery_percent,
        "is_plugged": 1,
        "idle_minutes": round(status.idle_seconds / 60.0, 1),
        "open_tabs_count": status.open_tabs_count,
        "recent_snoozes_24h": 0,
        "same_room_verified": 0,
        "category": category,
        "is_exam_week": 0,
        "label_positive": 1 if category in {"study", "coding", "docs"} else 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic RoomPulse student habit dataset.")
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, default=Path("data/synthetic_habits.csv"))
    parser.add_argument("--import-aw", type=Path, default=None, help="Optional ActivityWatch JSON export path")
    args = parser.parse_args()

    if args.import_aw:
        collector = ActivityWatchCollector()
        events = collector.import_bucket_export(args.import_aw)
        rows = events_to_habit_rows(events)
        out = save_habits_csv(rows, args.output)
        print(json.dumps({"imported_events": len(events), "rows": len(rows), "output": str(out)}))
        return

    rows = generate_synthetic_habits(days=args.days, seed=args.seed)
    out = save_habits_csv(rows, args.output)
    pos_rate = sum(r["label_positive"] for r in rows) / max(1, len(rows))
    meta = {
        "days": args.days,
        "seed": args.seed,
        "rows": len(rows),
        "positive_rate": round(pos_rate, 4),
        "output": str(out),
    }
    meta_path = out.with_suffix(".meta.json")
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
