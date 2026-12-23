"""Daily limits for the public demo, so visitors cannot use up the free Gemini quota."""
import json
import os
import threading
import time
from pathlib import Path

PER_VISITOR = 6


def demo_limit():
    """Demo requests per day for everyone together. 0 turns the demo off."""
    try:
        return max(int(os.getenv("DEMO_DAILY_LIMIT", "0")), 0)
    except ValueError:
        return 0


class DailyCounter:
    """Counts in memory, so a restart starts a new day."""

    def __init__(self):
        self._lock = threading.Lock()
        self.reset()

    def reset(self):
        self._day, self._total, self._visitors = None, 0, {}

    def refuse(self, visitor):
        """Count one use. Return why it is refused, or None when it is allowed."""
        with self._lock:
            today = int(time.time() // 86400)
            if today != self._day:
                self.reset()
                self._day = today
            if self._total >= demo_limit():
                return "The demo has reached its limit for today. Please come back tomorrow."
            if self._visitors.get(visitor, 0) >= PER_VISITOR:
                return "You have used all your demo requests for today. Thank you for trying it."
            self._total += 1
            self._visitors[visitor] = self._visitors.get(visitor, 0) + 1
            return None


counter = DailyCounter()


def saved_example():
    """An earlier answer, shown when the free quota of every model is used up."""
    example = json.loads((Path(__file__).parent / "demo_example.json").read_text())
    return {**example, "history": [], "reply": (
        "The free Gemini quota is used up for today, so I cannot answer this now. "
        "Here is a saved example instead. The request was: “Add a /version endpoint to the API.”")}
