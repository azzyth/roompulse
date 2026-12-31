"""Leakage-free feature engineering & bilingual explanations for the Habit Predictor."""

from __future__ import annotations

import math
from typing import Any

from roompulse.schemas import FeatureContribution


CATEGORIES = ("study", "coding", "docs", "browsing", "media", "gaming", "idle")

FEATURE_NAMES: list[str] = [
    "hour_sin",
    "hour_cos",
    "is_weekend",
    "is_leave_room",
    "battery_norm",
    "is_plugged",
    "idle_log",
    "tabs_log",
    "recent_snoozes_norm",
    "low_battery_unplugged",
    "late_night_awake",
    "same_room_verified",
    *[f"cat_{c}" for c in CATEGORIES],
]

FEATURE_LABELS: dict[str, tuple[str, str]] = {
    "hour_sin": ("Waktu dalam sehari", "Time of day"),
    "hour_cos": ("Pola jam aktif", "Active-hour rhythm"),
    "is_weekend": ("Pola akhir pekan", "Weekend schedule"),
    "is_leave_room": ("Keluar kamar saat laptop menyala", "Stepped out with laptop awake"),
    "battery_norm": ("Sisa baterai laptop", "Remaining laptop battery"),
    "is_plugged": ("Status charger tersambung", "Charger plugged in"),
    "idle_log": ("Lama laptop diam (idle)", "Laptop idle duration"),
    "tabs_log": ("Jumlah tab/jendela terbuka", "Open windows & tabs"),
    "recent_snoozes_norm": ("Riwayat snooze 24 jam terakhir", "Recent snoozes (24h)"),
    "low_battery_unplugged": ("Baterai rendah tanpa charger", "Low battery while unplugged"),
    "late_night_awake": ("Larut malam & laptop masih nyala", "Late night with laptop awake"),
    "same_room_verified": ("Terverifikasi satu ruangan (ggwave)", "Same-room verified (ggwave)"),
    "cat_study": ("Aktivitas terakhir: kuliah/riset", "Last activity: study/research"),
    "cat_coding": ("Aktivitas terakhir: coding", "Last activity: coding"),
    "cat_docs": ("Aktivitas terakhir: dokumen/skripsi", "Last activity: docs/thesis"),
    "cat_browsing": ("Aktivitas terakhir: browsing", "Last activity: browsing"),
    "cat_media": ("Aktivitas terakhir: hiburan/media", "Last activity: media/video"),
    "cat_gaming": ("Aktivitas terakhir: game", "Last activity: gaming"),
    "cat_idle": ("Laptop sedang diam tanpa tugas", "Laptop idle with no active task"),
}


def extract_feature_vector(record: dict[str, Any]) -> list[float]:
    """Convert a raw episode dict into a deterministic float feature vector (no target leakage)."""
    hour = float(record.get("hour", 14))
    is_weekend = 1.0 if int(record.get("is_weekend", 0)) else 0.0
    trigger = str(record.get("trigger", "enter_room"))
    is_leave = 1.0 if trigger == "leave_room" else 0.0

    battery = max(0.0, min(100.0, float(record.get("battery_percent", 60))))
    is_plugged = 1.0 if int(record.get("is_plugged", 0)) else 0.0
    idle_min = max(0.0, float(record.get("idle_minutes", 5.0)))
    tabs = max(0.0, float(record.get("open_tabs_count", 4)))
    snoozes = max(0.0, float(record.get("recent_snoozes_24h", 0)))
    same_room = 1.0 if int(record.get("same_room_verified", 0)) else 0.0
    category = str(record.get("category", "browsing")).lower()

    angle = 2.0 * math.pi * (hour / 24.0)
    low_batt_unplugged = 1.0 if (battery <= 40.0 and not is_plugged) else 0.0
    late_night = 1.0 if (hour >= 23.0 or hour <= 4.0) else 0.0

    vec = [
        math.sin(angle),
        math.cos(angle),
        is_weekend,
        is_leave,
        battery / 100.0,
        is_plugged,
        math.log1p(idle_min) / 4.5,
        math.log1p(tabs) / 3.5,
        min(1.0, snoozes / 5.0),
        low_batt_unplugged,
        late_night,
        same_room,
    ]
    for cat in CATEGORIES:
        vec.append(1.0 if category == cat else 0.0)
    return vec


def top_contributions_from_weights(
    features: list[float],
    weights: list[float],
    top_k: int = 3,
) -> list[FeatureContribution]:
    """Compute top-k feature attributions with human-readable ID/EN labels."""
    scored: list[tuple[float, str, float]] = []
    for name, x_val, w_val in zip(FEATURE_NAMES, features, weights):
        contrib = x_val * w_val
        if abs(contrib) < 1e-4:
            continue
        scored.append((abs(contrib), name, contrib))
    scored.sort(key=lambda item: item[0], reverse=True)
    out: list[FeatureContribution] = []
    for _, name, impact in scored[:top_k]:
        lbl_id, lbl_en = FEATURE_LABELS.get(name, (name, name))
        out.append(
            FeatureContribution(
                feature=name,
                impact=round(impact, 4),
                label_id=lbl_id,
                label_en=lbl_en,
            )
        )
    return out
