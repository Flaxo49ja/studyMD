"""Spaced repetition (SM-2) for studyMD flashcards."""
import json, os, uuid
from datetime import date, timedelta
from pathlib import Path

SR_PATH = Path(os.environ.get("STUDYMD_SR", str(Path.home() / ".local" / "share" / "studymd" / "flashcards.json")))


def _today():
    return date.today().isoformat()


def load():
    if SR_PATH.exists():
        try:
            return json.loads(SR_PATH.read_text())
        except Exception:
            return {"cards": []}
    return {"cards": []}


def save(data):
    SR_PATH.parent.mkdir(parents=True, exist_ok=True)
    SR_PATH.write_text(json.dumps(data, indent=2))


def add_card(q, a, source=""):
    data = load()
    card = {
        "id": uuid.uuid4().hex[:8],
        "q": q, "a": a, "source": source,
        "ease": 2.5, "interval": 0, "reps": 0,
        "due": _today(), "last": None, "history": []
    }
    data["cards"].append(card)
    save(data)
    return card


def due_cards():
    today = _today()
    return [c for c in load()["cards"] if c.get("due", today) <= today]


def review(card_id, quality):
    quality = max(0, min(5, int(quality)))
    data = load()
    for c in data["cards"]:
        if c["id"] == card_id:
            c["last"] = _today()
            c["history"].append({"date": _today(), "q": quality})
            if quality < 3:
                c["reps"] = 0
                c["interval"] = 1
            else:
                c["reps"] += 1
                if c["reps"] == 1:
                    c["interval"] = 1
                elif c["reps"] == 2:
                    c["interval"] = 6
                else:
                    c["interval"] = round(c["interval"] * c["ease"])
                c["ease"] = c["ease"] + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
                if c["ease"] < 1.3:
                    c["ease"] = 1.3
            c["due"] = (date.today() + timedelta(days=c["interval"])).isoformat()
            save(data)
            return c
    return None


def stats():
    cards = load()["cards"]
    today = _today()
    due = sum(1 for c in cards if c.get("due", today) <= today)
    return {"total": len(cards), "due": due,
            "learned": sum(1 for c in cards if c.get("reps", 0) >= 3)}
