"""Focus session manager for studyMD (mirrors yard CLI logic).

Shares state with the yard CLI via ~/.local/share/yard/state.json so both tools
stay in sync. Idle detection uses xprintidle; lockdown scans /proc (dry mode).
"""
import json, os, subprocess, threading, time
from pathlib import Path
from datetime import date

STATE_PATH = Path(os.environ.get("YARD_STATE", str(Path.home() / ".local" / "share" / "yard" / "state.json")))
BLOCKED = ["youtube", "mpv", "discord", "steam", "anime", "twitch", "reddit", "netflix", "spotify"]

PLANS = {
    "quick": (1, 1),
    "pomodoro": (25, 5),
    "hour": (60, 15),
    "deep": (90, 20),
}


def _today():
    return date.today().isoformat()


def load_state():
    if not STATE_PATH.exists():
        return {"tasks": [], "sessions": [], "day": {
            "date": _today(), "yard_earned_min": 0, "yard_spent_min": 0,
            "clean_streak": 0, "read_allowance_min": 0, "strikes": 0}}
    try:
        st = json.loads(STATE_PATH.read_text())
    except Exception:
        st = {}
    st.setdefault("tasks", [])
    st.setdefault("sessions", [])
    day = st.setdefault("day", {})
    day.setdefault("date", _today())
    # reset day if date changed
    if day.get("date") != _today():
        st["day"] = {"date": _today(), "yard_earned_min": 0, "yard_spent_min": 0,
                     "clean_streak": day.get("clean_streak", 0), "read_allowance_min": 0, "strikes": 0}
    for k in ("yard_earned_min", "yard_spent_min", "clean_streak", "read_allowance_min", "strikes"):
        st["day"].setdefault(k, 0)
    return st


def save_state(st):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(st, indent=2))


class FocusManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.paused = False
        self.reading_mode = False
        self.bailed = False
        self.task = None
        self.plan = "pomodoro"
        self.focus_min = 25
        self.rest_min = 5
        self.phase = "focus"  # focus | rest | done
        self.started_at = None
        self.phase_started_at = None
        self.phase_sec = 0
        self.focused_sec = 0
        self.idle_sec = 0
        self.reading_allowance_sec = 0
        self.strikes = 0
        self.thread = None
        self.stop_event = threading.Event()
        self.idle_threshold_ms = 60_000  # 1 min idle => pause accrual

    def start(self, task, plan="pomodoro", reading_allowance_min=0):
        with self.lock:
            if self.running:
                return False, "session already running"
            if plan not in PLANS:
                plan = "pomodoro"
            f, r = PLANS[plan]
            self.task = task
            self.plan = plan
            self.focus_min = f
            self.rest_min = r
            self.phase = "focus"
            self.started_at = time.time()
            self.phase_started_at = time.time()
            self.phase_sec = 0
            self.focused_sec = 0
            self.idle_sec = 0
            self.reading_allowance_sec = reading_allowance_min * 60
            self.strikes = 0
            self.bailed = False
            self.paused = False
            self.reading_mode = False
            self.running = True
            self.stop_event.clear()
        # ensure task exists in state
        st = load_state()
        if not any(t["name"] == task for t in st["tasks"]):
            st["tasks"].append({"name": task, "daily_goal_min": 120, "done_min": 0})
            save_state(st)
        self.reading_allowance_sec = st["day"].get("read_allowance_min", 0) * 60
        # consume read allowance (one-shot)
        if st["day"].get("read_allowance_min", 0) > 0:
            st["day"]["read_allowance_min"] = 0
            save_state(st)
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        return True, "started"

    def _idle_ms(self):
        try:
            out = subprocess.run(["xprintidle"], capture_output=True, text=True, timeout=3)
            return int(out.stdout.strip())
        except Exception:
            return 0

    def _lockdown_scan(self):
        try:
            for pid_dir in Path("/proc").iterdir():
                if not pid_dir.name.isdigit():
                    continue
                try:
                    cmd = (pid_dir / "cmdline").read_bytes().replace(b"\x00", b" ").decode(errors="ignore").lower()
                except Exception:
                    continue
                if any(k in cmd for k in BLOCKED):
                    return True
        except Exception:
            pass
        return False

    def _loop(self):
        lockdown_counter = 0
        while not self.stop_event.is_set():
            time.sleep(1)
            with self.lock:
                if not self.running or self.paused or self.bailed:
                    continue
                if self.phase == "done":
                    continue
                # idle check
                if self.reading_mode:
                    idle = False
                else:
                    idle_ms = self._idle_ms()
                    idle = idle_ms > (self.reading_allowance_sec * 1000 + self.idle_threshold_ms)
                if idle:
                    self.idle_sec += 1
                    continue
                self.focused_sec += 1
                self.phase_sec += 1
                # phase transition
                target = (self.focus_min if self.phase == "focus" else self.rest_min) * 60
                if self.phase_sec >= target:
                    if self.phase == "focus":
                        self.phase = "rest"
                        self.phase_sec = 0
                    else:
                        self.phase = "done"
                        self._finish(bailed=False)
                        self.running = False
                # lockdown scan every 10s
                lockdown_counter += 1
                if lockdown_counter >= 10:
                    lockdown_counter = 0
                    if self._lockdown_scan():
                        self.strikes += 1

    def pause(self):
        with self.lock:
            self.paused = not self.paused
        return self.paused

    def toggle_reading(self):
        with self.lock:
            self.reading_mode = not self.reading_mode
        return self.reading_mode

    def bail(self):
        with self.lock:
            self.bailed = True
        self._finish(bailed=True)
        self.running = False
        self.stop_event.set()
        return True

    def add_reading(self, mins=1):
        with self.lock:
            self.reading_allowance_sec += mins * 60
        return self.reading_allowance_sec

    def _finish(self, bailed):
        with self.lock:
            focused_min = self.focused_sec // 60
            ratio = self.rest_min / self.focus_min if self.focus_min else 0.5
            # multiplier
            st = load_state()
            streak = st["day"].get("clean_streak", 0)
            strikes = st["day"].get("strikes", 0) + self.strikes
            bonus = min(streak * 0.10, 1.0)
            penalty = min(strikes * 0.15, 0.9)
            multiplier = 1.0 + bonus - penalty
            earned = round(focused_min * ratio * multiplier)
            # update day
            st["day"]["strikes"] = strikes
            if not bailed:
                st["day"]["clean_streak"] = streak + 1
            else:
                st["day"]["clean_streak"] = 0
            st["day"]["yard_earned_min"] = st["day"].get("yard_earned_min", 0) + earned
            # update task done_min
            for t in st["tasks"]:
                if t["name"] == self.task:
                    t["done_min"] = t.get("done_min", 0) + focused_min
            # session record
            st["sessions"].append({
                "task": self.task,
                "started_at": int(self.started_at),
                "focused_min": focused_min,
                "idle_min": self.idle_sec // 60,
                "bailed": bailed,
            })
            # keep last 30 days of sessions? yard keeps all; fine
            save_state(st)
            self._last_earned = earned
            self._last_multiplier = multiplier

    def status(self):
        with self.lock:
            if not self.running and self.phase != "done":
                # idle
                pass
            phase_elapsed = self.phase_sec if self.running else 0
            target = (self.focus_min if self.phase == "focus" else self.rest_min) * 60
            remaining = max(0, target - phase_elapsed) if self.running else 0
            return {
                "running": self.running,
                "paused": self.paused,
            "reading_mode": self.reading_mode,
                "bailed": self.bailed,
                "task": self.task,
                "plan": self.plan,
                "phase": self.phase,
                "focus_min": self.focus_min,
                "rest_min": self.rest_min,
                "focused_sec": self.focused_sec,
                "idle_sec": self.idle_sec,
                "remaining_sec": int(remaining),
                "phase_elapsed_sec": int(phase_elapsed),
                "strikes": self.strikes,
                "last_earned": getattr(self, "_last_earned", None),
                "last_multiplier": getattr(self, "_last_multiplier", None),
            }

    def stop(self):
        self.stop_event.set()
        if self.running:
            self.bail()


# singleton
manager = FocusManager()
