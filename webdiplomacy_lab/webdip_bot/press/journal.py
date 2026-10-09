"""Per-game memory. The Journal holds the press record. The Workspace holds the LLM's plan.
Opponent profiles (relationships, claims, aggression) are in profiles.py. Every journal
event is also printed as one JSON line, so seat logs carry the full record."""

import json
import time

from webdip_bot.dipmap import POWER
from webdip_bot.press.profiles import NOTE_LIMIT, phase_label


def emit(policy, **fields):
    print(json.dumps({"policy": policy, **fields}), flush=True)


class Workspace:
    """plan.md, kept in memory and dumped to the log after every movement phase."""

    def __init__(self):
        self.plan = "(empty: write your strategic plan with update_plan)"

    def set_plan(self, text):
        self.plan = text[:NOTE_LIMIT * 2]


class Journal:
    def __init__(self, policy, me):
        self.policy, self.me = policy, me
        self.seen_ids = set()
        self.messages = []  # every message in or out, in arrival order

    def log(self, **fields):
        emit(self.policy, t=round(time.time(), 1), **fields)

    # --- press -------------------------------------------------------------------------

    def ingest(self, raw_messages):
        """Add unseen messages (private or public). Returns the new ones."""
        fresh = []
        for m in sorted(raw_messages, key=lambda m: m["id"]):
            if m["id"] in self.seen_ids:
                continue
            self.seen_ids.add(m["id"])
            entry = {"id": m["id"], "turn": int(m["turn"]), "from": int(m["fromCountryID"]),
                     "to": int(m["toCountryID"]), "text": m["message"]}
            self.messages.append(entry)
            if entry["from"] != self.me:
                fresh.append(entry)
                self.log(event="press_in", id=entry["id"], turn=entry["turn"], frm=POWER.get(entry["from"]),
                         to="ALL" if entry["to"] == 0 else "us", text=entry["text"])
        return fresh

    def sent(self, turn, to, text):
        self.log(event="press_out", turn=turn, to="ALL" if to == 0 else POWER[to], text=text)

    @staticmethod
    def render_message(m, me):
        frm = "you" if m["from"] == me else POWER.get(m["from"], "?")
        to = "ALL (public)" if m["to"] == 0 else ("you" if m["to"] == me else POWER.get(m["to"], "?"))
        return f'<press phase="{phase_label(m["turn"])}" from="{frm}" to="{to}">{m["text"]}</press>'

    def conversation(self, power_id, limit=12):
        """Recent private messages between us and one power."""
        thread = [m for m in self.messages if {m["from"], m["to"]} == {self.me, power_id}]
        return [self.render_message(m, self.me) for m in thread[-limit:]]
