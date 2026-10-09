"""Opponent profiles: one persistent record per other power.

Each profile holds:
- `allied` (bool) and `trust` (0-1): the agent's judgment, with a history of every change and
  its reason. These are the search's default stance toward that power (see
  SearchService.resolve).
- `claims`: things that power said to us, and promises we made to it, with their resolution.
  The agent records and resolves claims. The harness adds a `check` (what the adjudicated
  orders show) for claims about concrete orders or DMZs, but never resolves them itself:
  recorded claims are often wrong (reversed DMZs, wrong season), so the agent judges.
- `aggression`: every move or support that power ordered into a province held or owned by
  another power, from the adjudicated history. Written only by the harness.
- `notes`: the agent's free text.

The whole structure is one JSON file, rewritten after every change, so it survives a
restart of the bot process within a game. Neutral and hostile are deliberately not
separate states: a single skirmish is not a war, and the aggression record shows what
actually happened.
"""

import json
from pathlib import Path

from webdip_bot.dipmap import COUNTRY, POWER

DEFAULT_TRUST = 0.5
NOTE_LIMIT = 1800
CLAIM_KINDS = ("promise", "intention", "information", "threat", "request")
OUTCOMES = ("kept", "broken", "true", "false", "void")


def phase_label(turn):
    return f"{'S' if turn % 2 == 0 else 'F'}{1901 + turn // 2}"


def turn_of(label):
    """'S1903' / 'F1903' -> turn number. Raises ValueError."""
    text = label.strip().upper()
    if len(text) != 5 or text[0] not in "SF" or not text[1:].isdigit():
        raise ValueError(f"phase {label!r} must look like S1903 or F1903")
    return (int(text[1:]) - 1901) * 2 + (text[0] == "F")


class Profiles:
    def __init__(self, me, path, log):
        self.me, self.path, self.log = me, Path(path), log
        if self.path.is_file():
            self.data = json.loads(self.path.read_text())
        else:
            self.data = {"processed_turns": [],
                         "powers": {POWER[c]: {"allied": False, "trust": DEFAULT_TRUST, "relationship_history": [],
                                               "claims": [], "aggression": [], "notes": ""}
                                    for c in POWER if c != me}}
        self.powers = self.data["powers"]

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=1))

    def get(self, name):
        key = name.strip().upper()
        if key not in self.powers:
            raise ValueError(f"unknown power {name!r}; use one of {', '.join(self.powers)}")
        return key, self.powers[key]

    # --- agent edits ---------------------------------------------------------------------

    def set_relationship(self, name, turn, allied, trust, reason):
        key, p = self.get(name)
        if allied is not None:
            p["allied"] = bool(allied)
        if trust is not None:
            p["trust"] = round(min(max(float(trust), 0.0), 1.0), 2)
        entry = {"phase": phase_label(turn), "allied": p["allied"], "trust": p["trust"], "reason": reason}
        p["relationship_history"].append(entry)
        self.save()
        self.log(event="relationship", power=key, **entry)
        return f"{key}: allied={p['allied']}, trust={p['trust']}"

    def record_claim(self, name, turn, by, kind, text, due_turn, orders, dmz):
        """`orders` are [(text, signature)] already parsed; `dmz` [(abbr, province)]."""
        key, p = self.get(name)
        by = by.strip().upper()
        if by not in ("THEM", "US"):
            raise ValueError("by must be THEM (their claim or promise) or US (our promise to them)")
        if kind not in CLAIM_KINDS:
            raise ValueError(f"kind must be one of {', '.join(CLAIM_KINDS)}")
        claim = {"id": f"{key[:3]}-{len(p['claims']) + 1}", "by": by, "kind": kind, "text": text,
                 "made": phase_label(turn), "due": phase_label(due_turn), "due_turn": due_turn,
                 "orders": [t for t, _ in orders], "order_signatures": [list(s) for _, s in orders],
                 "dmz": [a for a, _ in dmz], "dmz_provinces": [prov for _, prov in dmz],
                 "check": None, "status": "open", "resolution": None}
        p["claims"].append(claim)
        self.save()
        self.log(event="claim", power=key, **{k: v for k, v in claim.items() if not k.endswith(("signatures", "provinces"))})
        return f"recorded {claim['id']} (due {claim['due']})"

    def resolve_claim(self, name, claim_id, turn, outcome, note):
        key, p = self.get(name)
        claim = next((c for c in p["claims"] if c["id"].upper() == claim_id.strip().upper()), None)
        if claim is None:
            raise ValueError(f"{key} has no claim {claim_id!r}")
        if outcome not in OUTCOMES:
            raise ValueError(f"outcome must be one of {', '.join(OUTCOMES)}")
        claim["status"], claim["resolution"] = outcome, {"phase": phase_label(turn), "note": note}
        self.save()
        self.log(event="claim_resolved", power=key, id=claim["id"], outcome=outcome, note=note)
        return f"{claim['id']}: {outcome}"

    def set_notes(self, name, text):
        key, p = self.get(name)
        p["notes"] = text[:NOTE_LIMIT]
        self.save()
        return f"notes on {key} saved"

    # --- harness facts -------------------------------------------------------------------

    def update_from_history(self, history, board, abbr):
        """Add aggression and claim checks for every adjudicated movement phase not yet seen.

        `board` gives static map facts (province of a territory, supply centres); `abbr` maps
        a province id to its abbreviation. A unit counts as attacking a power when it moves, or
        supports a move, into a province that at the start of the phase held that power's unit
        or was its supply centre."""
        supply = set(board.supply)
        done = set(self.data["processed_turns"])
        for ph in history.get("phases", []):
            turn = int(ph["turn"])
            if ph["phase"] != "Diplomacy" or not ph.get("orders") or turn in done:
                continue
            holder = {board.province(u["terrID"]): int(u["countryID"]) for u in ph.get("units") or []}
            owner = {board.province(c["terrID"]): int(c["countryID"]) for c in ph.get("centers") or []
                     if board.province(c["terrID"]) in supply}
            events = []
            for o in ph["orders"]:
                if o["type"] not in ("Move", "Support move") or not o.get("toTerrID"):
                    continue
                attacker, target = int(o["countryID"]), board.province(o["toTerrID"])
                victim = holder.get(target) or owner.get(target)
                if not victim or victim == attacker:
                    continue
                kind = "move" if o["type"] == "Move" else "support"
                origin = abbr(board.province(o["terrID"]))
                event = {"phase": phase_label(turn), "target": POWER[victim], "province": abbr(target), "kind": kind,
                         "order": f"{origin} -> {abbr(target)}" if kind == "move" else f"{origin} supports into {abbr(target)}",
                         "success": bool(o.get("success")), "against_us": victim == self.me}
                events.append((attacker, event))
                if attacker != self.me:
                    self.powers[POWER[attacker]]["aggression"].append(event)
            self._check_claims(turn, ph["orders"], board)
            self.data["processed_turns"].append(turn)
            self.log(event="aggression", turn=turn, events=[{"by": POWER[a], **e} for a, e in events])
        self.save()

    def _check_claims(self, turn, orders, board):
        def sig(o):
            return (o["type"], board.province(o["terrID"]),
                    board.province(o["toTerrID"]) if o.get("toTerrID") else 0,
                    board.province(o["fromTerrID"]) if o.get("fromTerrID") else 0)
        for key, p in self.powers.items():
            for claim in p["claims"]:
                if claim["due_turn"] != turn or claim["check"] is not None:
                    continue
                if not claim["orders"] and not claim["dmz"]:
                    continue
                by = self.me if claim["by"] == "US" else COUNTRY[key]
                played = [o for o in orders if int(o["countryID"]) == by]
                signatures = {sig(o) for o in played}
                lines = [f"{text}: {'played' if tuple(s) in signatures else 'NOT played'}"
                         for text, s in zip(claim["orders"], claim["order_signatures"])]
                for abbr_text, prov in zip(claim["dmz"], claim["dmz_provinces"]):
                    entries = [o for o in played if o["type"] == "Move" and o.get("toTerrID")
                               and board.province(o["toTerrID"]) == prov]
                    if not entries:
                        lines.append(f"stayed out of {abbr_text}")
                    else:
                        lines.append(f"moved into {abbr_text} ({'succeeded' if any(o.get('success') for o in entries) else 'attempt failed'})")
                claim["check"] = "; ".join(lines)
                self.log(event="claim_check", power=key, id=claim["id"], check=claim["check"])

    # --- views ---------------------------------------------------------------------------

    def summary(self, current_turn):
        """Briefing view: relationship, open claims, and recent aggression per power."""
        recent = {phase_label(t) for t in (current_turn - 1, current_turn - 2)}
        parts = []
        for key, p in self.powers.items():
            last = p["relationship_history"][-1] if p["relationship_history"] else None
            head = f"### {key}: {'ALLIED' if p['allied'] else 'not allied'}, trust {p['trust']}"
            if last:
                head += f" (last set {last['phase']}: {last['reason']})"
            lines = [head]
            open_claims = [c for c in p["claims"] if c["status"] == "open"]
            for c in open_claims[-8:]:
                who = "they" if c["by"] == "THEM" else "we"
                check = f" | check: {c['check']}" if c["check"] else ""
                lines.append(f"- open {c['id']} ({who}, {c['kind']}, due {c['due']}): {c['text']}{check}")
            resolved = [c for c in p["claims"] if c["status"] != "open"]
            if resolved:
                tally = {}
                for c in resolved:
                    tally[c["status"]] = tally.get(c["status"], 0) + 1
                lines.append("- resolved claims: " + ", ".join(f"{n} {s}" for s, n in sorted(tally.items())))
            hits = [a for a in p["aggression"] if a["phase"] in recent]
            if hits:
                lines.append("- recent aggression: " + "; ".join(
                    f"{a['phase']} {a['order']} vs {'US' if a['against_us'] else a['target']}"
                    f"{'' if a['success'] else ' (failed)'}" for a in hits))
            against_us = sum(1 for a in p["aggression"] if a["against_us"])
            if against_us:
                lines.append(f"- attacks on us all game: {against_us}")
            if p["notes"]:
                lines.append("- notes: " + p["notes"])
            parts.append("\n".join(lines))
        return "\n\n".join(parts)

    def full(self, name):
        key, p = self.get(name)
        claims = [{k: v for k, v in c.items() if k not in ("order_signatures", "dmz_provinces", "due_turn")}
                  for c in p["claims"]]
        return {"power": key, **{k: v for k, v in p.items() if k != "claims"}, "claims": claims}

    def stances(self):
        """Search defaults: {country_id: ("ally" | "neutral", trust)}."""
        return {COUNTRY[k]: ("ally" if p["allied"] else "neutral", p["trust"]) for k, p in self.powers.items()}

    def snapshot(self):
        return self.data
