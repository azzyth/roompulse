"""Lightweight extractive NLP summarizer with natural ID/EN copywriting.

Follows docs/copywriting-guide.md: concise, grounded in concrete open files/tabs,
free of robotic AI clichés, and strictly respectful of redacted private windows.
"""

from __future__ import annotations

import re
from collections import Counter

from roompulse.nlp.olmicro_adapter import OlmicroOptionalAdapter
from roompulse.schemas import ActivityCategory, ContextSummary, LangCode, SystemStatus, TriggerType, WindowEvent


CATEGORY_RULES: list[tuple[ActivityCategory, tuple[str, ...]]] = [
    ("coding", ("code", "vscode", "pycharm", "intellij", "terminal", "powershell", "wt.exe", "github", "gitlab", ".py", ".ts", ".tsx", ".ipynb", "jupyter", "localhost")),
    ("docs", ("word", "winword", "docs.google", "notion", "obsidian", "overleaf", "latex", "skripsi", "makalah", "laporan", "draft", "bab", ".docx", ".pdf", "libreoffice")),
    ("study", ("scholar", "arxiv", "coursera", "udemy", "classroom", "moodle", "elearning", "kuliah", "materi", "slides", "powerpoint", "anki", "quiz", "jurnal", "paper")),
    ("gaming", ("steam", "valorant", "genshin", "dota", "minecraft", "roblox", "epicgames", "honkai", "mobile legends")),
    ("media", ("youtube", "netflix", "spotify", "tiktok", "twitch", "disney", "bilibili", "instagram", "twitter", "x.com", "reddit")),
    ("browsing", ("chrome", "edge", "firefox", "brave", "opera", "arc", "browser")),
]

STOPWORDS = {
    "the", "and", "for", "with", "from", "this", "that", "your", "into", "about",
    "google", "chrome", "microsoft", "edge", "mozilla", "firefox", "visual", "studio",
    "code", "window", "untitled", "new", "tab", "page", "app", "exe", "com", "org",
    "yang", "dan", "untuk", "dari", "ini", "itu", "pada", "dengan", "di", "ke", "atau",
    "redacted", "private",
}


def classify_activity(events: list[WindowEvent], status: SystemStatus) -> ActivityCategory:
    """Classify the laptop's dominant recent activity category."""
    if status.idle_seconds >= 2700 and not events:
        return "idle"

    scores: Counter[ActivityCategory] = Counter()
    corpus_items = [(e.app, e.title, e.url or "", max(1.0, e.duration_sec)) for e in events if not e.redacted]
    if not corpus_items:
        corpus_items = [(status.active_app, status.active_title, "", 60.0)]

    for app, title, url, weight in corpus_items:
        text = f"{app} {title} {url}".lower()
        for category, patterns in CATEGORY_RULES:
            if any(p in text for p in patterns):
                scores[category] += weight
                break

    if not scores:
        return "idle" if status.idle_seconds >= 1200 else "browsing"
    return scores.most_common(1)[0][0]


def _extract_primary_focus(events: list[WindowEvent], status: SystemStatus) -> str:
    for ev in events:
        if ev.redacted:
            continue
        cleaned = _clean_title(ev.title)
        if cleaned:
            return cleaned
    return _clean_title(status.active_title) or status.active_app


def _clean_title(title: str) -> str:
    if not title or title == "[Redacted private window]":
        return ""
    # Strip trailing app suffixes like " - Google Chrome" or " - Microsoft Word"
    parts = re.split(r"\s+[—–-]\s+", title.strip())
    head = parts[0].strip() if parts else title.strip()
    if len(head) > 54:
        head = head[:51].rstrip() + "..."
    return head


def _extract_keywords(events: list[WindowEvent], status: SystemStatus, limit: int = 5) -> list[str]:
    counts: Counter[str] = Counter()
    texts = [ev.title for ev in events if not ev.redacted]
    if not texts and status.active_title:
        texts = [status.active_title]
    for text in texts:
        for token in re.findall(r"[A-Za-z0-9_.-]{3,}", text):
            low = token.lower().strip("._-")
            if low in STOPWORDS or low.isdigit() or len(low) < 3:
                continue
            counts[token.strip("._-")] += 1
    return [kw for kw, _ in counts.most_common(limit)]


def _idle_label(idle_seconds: int, lang: LangCode) -> str:
    mins = max(1, round(idle_seconds / 60))
    if lang == "id":
        return f"{mins} menit" if idle_seconds >= 60 else "baru saja"
    return f"{mins} min" if idle_seconds >= 60 else "just now"


class ContextSummarizer:
    """Produces natural ID/EN Notion-style card copy and voice nudge scripts."""

    def __init__(self, olmicro: OlmicroOptionalAdapter | None = None) -> None:
        self.olmicro = olmicro

    def summarize(
        self,
        *,
        status: SystemStatus,
        events: list[WindowEvent],
        trigger: TriggerType,
        lang: LangCode = "id",
    ) -> tuple[ContextSummary, str]:
        category = classify_activity(events, status)
        redacted_count = sum(1 for e in events if e.redacted)
        focus = _extract_primary_focus(events, status)
        keywords = _extract_keywords(events, status)
        idle_txt = _idle_label(status.idle_seconds, lang)
        batt = status.battery_percent
        tabs = max(status.open_tabs_count, len({e.title for e in events if not e.redacted}))

        headline, body, next_steps, voice = self._compose_natural_copy(
            lang=lang,
            trigger=trigger,
            category=category,
            focus=focus,
            batt=batt,
            is_plugged=status.is_plugged,
            idle_txt=idle_txt,
            tabs=tabs,
        )

        backend = "extractive_nlp"
        if self.olmicro and self.olmicro.available:
            refined = self.olmicro.refine_one_liner(
                f"category={category}; focus={focus}; battery={batt}%; idle={idle_txt}; tabs={tabs}",
                lang=lang,
            )
            if refined:
                body = refined
                backend = "olmicro_adapter"

        summary = ContextSummary(
            category=category,
            headline=headline,
            body=body,
            next_steps=next_steps,
            keywords=keywords,
            redacted_count=redacted_count,
            summarizer_backend=backend,
        )
        return summary, voice

    def _compose_natural_copy(
        self,
        *,
        lang: LangCode,
        trigger: TriggerType,
        category: ActivityCategory,
        focus: str,
        batt: int,
        is_plugged: bool,
        idle_txt: str,
        tabs: int,
    ) -> tuple[str, str, list[str], str]:
        plug_id = "tersambung charger" if is_plugged else f"baterai {batt}%"
        plug_en = "plugged in" if is_plugged else f"{batt}% battery"

        if trigger == "leave_room":
            if lang == "id":
                headline = f"Laptop masih nyala di kamar ({batt}%)"
                body = (
                    f"Kamu kayaknya sudah keluar kamar, tapi laptop masih nyala "
                    f"({plug_id}, diam {idle_txt}). Terakhir kebuka: {focus}. "
                    f"Mau di-sleep dari HP?"
                )
                next_steps = [
                    "Sleep laptop dari HP biar baterai aman dan tidak panas.",
                    f"Catat dulu poin terakhir soal {focus} sebelum lupa.",
                ]
                voice = f"Eh, kamu kayaknya keluar kamar tapi laptop masih nyala, baterai {batt} persen. Mau di-sleep?"
                return headline, body, next_steps, voice

            headline = f"Laptop left awake in your room ({batt}%)"
            body = (
                f"Looks like you stepped out while your laptop stayed awake "
                f"({plug_en}, idle {idle_txt}). Last open: {focus}. "
                f"Put it to sleep from here?"
            )
            next_steps = [
                "Sleep the laptop remotely to save battery and keep it cool.",
                f"Jot a quick to-do for {focus} so you don't lose your place.",
            ]
            voice = f"Heads up, your laptop is still awake in your room at {batt} percent battery. Want to put it to sleep?"
            return headline, body, next_steps, voice

        # enter_room or manual_check
        if lang == "id":
            if category in {"docs", "study", "coding"}:
                headline = f"Lanjut {focus}?"
                body = (
                    f"Laptop masih nyala di meja ({plug_id}, {tabs} tab/jendela aktif). "
                    f"Terakhir kebuka: {focus}. Mau lanjut 25 menit atau tidur dulu?"
                )
                next_steps = [
                    f"Mulai sesi fokus 25 menit di {focus}.",
                    "Tulis 1 checklist kecil kalau mau dilanjut nanti malam.",
                ]
                voice = f"Laptopmu masih nyala di meja, baterai {batt} persen. Terakhir buka {focus}. Mau lanjut 25 menit atau tidur?"
            else:
                headline = f"Laptop masih nyala ({batt}%)"
                body = (
                    f"Laptop belum tidur di meja ({plug_id}, diam {idle_txt}). "
                    f"Terakhir di {focus}. Mau langsung dipakai lagi atau di-sleep?"
                )
                next_steps = [
                    "Tutup tab yang tidak perlu atau sleep laptop kalau sedang istirahat.",
                    "Buka catatan to-do kalau ada tugas kuliah yang mau dicicil.",
                ]
                voice = f"Laptop masih nyala di meja dengan baterai {batt} persen. Mau dipakai lagi atau di-sleep?"
            return headline, body, next_steps, voice

        if category in {"docs", "study", "coding"}:
            headline = f"Pick up {focus}?"
            body = (
                f"Your laptop is still awake at your desk ({plug_en}, {tabs} open windows/tabs). "
                f"You left off on {focus}. Pick back up for 25 min, or put it to sleep?"
            )
            next_steps = [
                f"Start a 25-minute focus block on {focus}.",
                "Drop a quick to-do note if you'd rather come back later.",
            ]
            voice = f"Your laptop is still awake at {batt} percent battery, last open on {focus}. Ready for 25 minutes or time to sleep it?"
        else:
            headline = f"Laptop still awake ({batt}%)"
            body = (
                f"Your laptop is still up on your desk ({plug_en}, idle {idle_txt}). "
                f"Last open: {focus}. Jump back in or put it to sleep?"
            )
            next_steps = [
                "Sleep the laptop if you are taking a break.",
                "Capture one quick task in your checklist if something is pending.",
            ]
            voice = f"Your laptop is still awake at {batt} percent battery. Jump back in or put it to sleep?"
        return headline, body, next_steps, voice
