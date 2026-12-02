#!/usr/bin/env python3
"""Render compiled strategy builds as one interactive HTML page (the strategy viewer).

The page shows every component of a build (Knowledge, Situations, Rules, Capabilities, Skills,
Primitives, Communication) as a connected map and as the full document. Clicking a component
shows its specification, its connections, its latest metrics, its change history and, on
request, its compiled BASIC unit. The whole policy.bas is available too, hidden by default.

Everything comes from files the lab already writes:

    strategy/compiled/<build>/work_order.json   component text, parsed fields, uses
    strategy/compiled/<build>/map.json          rules, roles, telemetry codes
    strategy/compiled/<build>/report.json       new/changed/reused units, compiler guesses
    strategy/compiled/<build>/version.json      gates, engine, compiler, source commit
    strategy/compiled/<build>/units/*.bas       one compiled BASIC unit per component
    strategy/compiled/uploads.jsonl             build -> uploaded policy version (vN)
    best_practices.md                           hosted A/B evidence per version (lineage tables)
    episode_data/**/episode.json + results.json hosted results for the build's policy version
    seat logs (PWD/PWE/PWB/PWC telemetry)       local activation metrics per component

Activation metrics need seat logs. Record them locally (own policy vs the base starter):

    uv run python paintbot_pw_lab/tools/pw_intent.py record \\
        paintbot_pw_lab/strategy/compiled/<build>/policy.bas \\
        paintbot_pw_lab/reference/base-bassy-28030de6.bas --seeds 1-6 --sides 0,1 \\
        --out paintbot_pw_lab/analysis/strategy_view/telemetry/<build>

Without that directory the tool falls back to the build's 720-tick G5 recording under
tmp/strategy-evidence/<build>/telemetry, and the page says which sample it used.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pw_cli  # noqa: E402
import pw_intent  # noqa: E402

LAB = pw_cli.LAB
COMPILED = LAB / "strategy" / "compiled"
TEMPLATE = Path(__file__).resolve().parent / "strategy_view.html"
HEARTBEAT_TICKS = 24  # PWD prints on change and at least every 24 ticks (strategy file format §6)
MARGIN_DIVISOR = 1200  # rated outcome = clamp(0.5 + glory margin / 1200, 0, 1) (best_practices.md)
FULL_REBUILD_SHARE = 0.8  # a build that touches this share of units is a regeneration, not a behavior edit
KIND_ORDER = ("P", "K", "S", "SK", "C", "COM", "ST")


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def uploads() -> dict[str, dict]:
    """build id -> latest upload record (policy_ref, policy_version_id, date)."""
    records = {}
    path = COMPILED / "uploads.jsonl"
    if path.is_file():
        for line in path.read_text().splitlines():
            if line.strip():
                record = json.loads(line)
                records[record["build_id"]] = record
    return records


def commit_subject(commit: str) -> str:
    result = subprocess.run(["git", "-C", str(LAB), "log", "-1", "--format=%s", commit],
                            capture_output=True, text=True)
    return result.stdout.strip()


def lineage_evidence() -> dict[str, dict]:
    """Version (e.g. 'v29') -> {change, evidence, verdict} from best_practices.md's two tables."""
    text = (LAB / "best_practices.md").read_text(encoding="utf-8")
    evidence = {}
    section = None
    for line in text.splitlines():
        if line.startswith("## "):
            section = line
        if not line.startswith("| ") or line.startswith("| ---"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if "champion lineage" in (section or "") and re.fullmatch(r"v\d+", cells[0]):
            evidence[cells[0]] = {"change": cells[1], "evidence": cells[2], "verdict": "kept"}
        elif "Refuted" in (section or ""):
            match = re.search(r"\((v\d+)\)", cells[0])
            if match:
                evidence[match[1]] = {"change": cells[0], "evidence": cells[1], "verdict": "refuted"}
    return evidence


def build_chain(build_id: str) -> list[str]:
    chain, seen = [], set()
    while build_id and build_id not in seen and (COMPILED / build_id / "work_order.json").is_file():
        seen.add(build_id)
        chain.append(build_id)
        build_id = load_json(COMPILED / build_id / "work_order.json").get("previous_build")
    return chain


def component_histories(build_id: str, upload_records: dict, evidence: dict) -> dict[str, list[dict]]:
    """Component -> builds in this build's ancestry where the component was new or changed."""
    histories = defaultdict(list)
    for ancestor in build_chain(build_id):
        order = load_json(COMPILED / ancestor / "work_order.json")
        units = order["units"]
        touched = {unit: status for unit, status in units.items() if status in ("new", "changed")}
        full = len(touched) >= FULL_REBUILD_SHARE * len(units) and len(units) > 3
        ref = upload_records.get(ancestor, {}).get("policy_ref")
        version = ref.split(":")[-1] if ref else None
        entry = {"build": ancestor, "ref": ref, "date": order["created"][:10],
                 "subject": commit_subject(order["source_commit"]),
                 "commit": order["source_commit"][:8], "full_rebuild": full,
                 "evidence": evidence.get(version) if version else None}
        for unit, status in touched.items():
            histories[unit].append({**entry, "status": status})
    return histories


def kind_of(component_id: str) -> str:
    return component_id.split(".", 1)[0]


# ---------------------------------------------------------------- telemetry

def telemetry_root(build_id: str, overrides: dict[str, str]) -> Path | None:
    candidates = [Path(overrides[build_id])] if build_id in overrides else [
        pw_cli.default_out("strategy_view", "telemetry", build_id),
        LAB / "tmp" / "strategy-evidence" / build_id / "telemetry"]
    return next((path for path in candidates if path.is_dir() and any(path.glob("*/player-*.log"))), None)


def seat_lines(root: Path):
    """Yield (episode name, seat, lines) for the candidate (policy A) seats of every recording."""
    for episode in sorted(path for path in root.iterdir() if path.is_dir()):
        side = re.search(r"_a([01])$", episode.name)
        if side is None:
            continue
        for log in sorted(episode.glob("player-*.log")):
            seat = int(log.stem.split("-")[1])
            if seat % 2 == int(side[1]):
                yield episode, seat, log.read_text(errors="replace").splitlines()


def local_outcomes(root: Path) -> dict:
    """Local results of policy A (wins and mean rated outcome) from each recording's coworld_results.json."""
    wins, outcomes = 0, []
    for episode in sorted(path for path in root.iterdir() if path.is_dir()):
        side = re.search(r"_a([01])$", episode.name)
        results = episode / "coworld_results.json"
        if side is None or not results.is_file():
            continue
        data = load_json(results)
        ours = int(side[1])
        scores = data.get("scores") or [0.0, 0.0]
        margin = scores[ours] - scores[1 - ours]
        outcomes.append(min(1.0, max(0.0, 0.5 + margin / MARGIN_DIVISOR)))
        wins += str(data.get("outcome")) == side[1]
    opponent = re.search(r"_vs_(.+?)(?:-[0-9a-f]{8})?_s\d+_a[01]$", next(
        (path.name for path in root.iterdir() if path.is_dir()), ""))
    return {"games": len(outcomes), "wins": wins, "opponent": opponent[1] if opponent else None,
            "mean_outcome": round(sum(outcomes) / len(outcomes), 3) if outcomes else None}


def summarize_values(values: list[int]) -> dict:
    counts = Counter(values)
    return {"n": len(values), "mean": round(sum(values) / len(values), 2), "min": min(values),
            "max": max(values),
            "top": [[value, round(count / len(values), 3)] for value, count in counts.most_common(3)]}


def activation_metrics(root: Path, mapping: dict, report: pw_cli.Report) -> dict:
    """Per-component activity from PWD/PWE/PWB/PWC lines of our own seats."""
    codes = mapping["codes"]
    rule_by_code = {code: rule for rule, code in codes["rule"].items()}
    cap_by_code = {code: cap for cap, code in codes["capability"].items()}
    situations = codes["situation"]
    knowledge_by_code = {code: k for k, code in codes["knowledge"].items()}
    message_by_code = {code: m for m, code in codes["message"].items()}
    event_names = {code: name for name, code in codes["event"].items()}

    rule_ticks, cap_ticks, flag_ticks = Counter(), Counter(), Counter()
    events = defaultdict(Counter)
    beliefs = defaultdict(lambda: defaultdict(list))
    messages = defaultdict(lambda: {"sent": 0, "received": 0, "fields": defaultdict(list)})
    total_ticks = 0
    episodes, seats, bad_lines = set(), 0, 0
    for episode, seat, lines in seat_lines(root):
        episodes.add(episode.name)
        seats += 1
        decisions = []
        for line in lines:
            if not line.startswith("PW"):
                continue
            try:
                parsed = pw_intent.parse_telemetry_line(line, mapping)
            except pw_intent.IntentError:
                bad_lines += 1
                continue
            for record in parsed:
                kind = record["kind"]
                if kind == "PWD":
                    decisions.append(record)
                elif kind == "PWE":
                    events[cap_by_code[record["c"]]][event_names.get(record["e"], str(record["e"]))] += 1
                elif kind == "PWB":
                    knowledge = knowledge_by_code[record["k"]]
                    fields = mapping["components"][knowledge]["log_fields"]
                    offset = 0
                    for field in fields:
                        cells = record["d"][offset:offset + field["cells"]]
                        offset += field["cells"]
                        beliefs[knowledge][field["name"]].extend(cells)
                elif kind == "PWC":
                    message = messages[message_by_code[record["m"]]]
                    message["sent" if record["s"] == 1 else "received"] += 1
                    fields = mapping["components"][message_by_code[record["m"]]].get("log_fields", [])
                    for field, value in zip(fields, record["d"]):
                        message["fields"][field["name"]].append(value)
        decisions.sort(key=lambda record: record["t"])
        for index, record in enumerate(decisions):
            following = decisions[index + 1]["t"] if index + 1 < len(decisions) else record["t"] + HEARTBEAT_TICKS
            weight = max(0, min(following - record["t"], HEARTBEAT_TICKS))
            total_ticks += weight
            rule_ticks[rule_by_code.get(record["r"], "idle")] += weight
            cap_ticks[cap_by_code.get(record["c"], "idle")] += weight
            for situation, code in situations.items():
                word, bit = divmod(code - 1, 31)
                if record["f"][word] >> bit & 1:
                    flag_ticks[situation] += weight
    if bad_lines:
        report.fail(str(root), "telemetry_parse", f"{bad_lines} telemetry lines did not parse against this build's map")

    def share(counter, key):
        return round(counter[key] / total_ticks, 4) if total_ticks else None

    per_component = {}
    for rule in codes["rule"]:
        per_component[rule] = {"kind": "rule", "share": share(rule_ticks, rule)}
    for cap in codes["capability"]:
        per_component[cap] = {"kind": "capability", "share": share(cap_ticks, cap), "events": dict(events[cap])}
    for situation in situations:
        per_component[situation] = {"kind": "situation", "share": share(flag_ticks, situation)}
    for knowledge in codes["knowledge"]:
        logged = beliefs.get(knowledge)
        per_component[knowledge] = {"kind": "knowledge", "fields": {
            name: summarize_values(values) for name, values in logged.items() if values} if logged else None}
    for message in codes["message"]:
        data = messages.get(message)
        per_component[message] = {"kind": "message",
                                  "sent": data["sent"] if data else 0,
                                  "received": data["received"] if data else 0,
                                  "fields": {name: summarize_values(values)
                                             for name, values in (data["fields"].items() if data else []) if values}}
    try:
        sample = str(root.relative_to(LAB))
    except ValueError:
        sample = str(root)
    return {"source": sample, "episodes": len(episodes), "seats": seats, "decision_ticks": total_ticks,
            "outcomes": local_outcomes(root), "components": per_component}


# ---------------------------------------------------------------- hosted results

def hosted_results(version_id: str | None, episode_root: Path) -> dict | None:
    """Our policy version's hosted episodes, per opponent: games, wins, mean rated outcome."""
    if not version_id or not episode_root.is_dir():
        return None
    seen = {}
    for path in episode_root.rglob("episode.json"):
        text = path.read_text(errors="replace")
        if version_id not in text:
            continue
        episode = json.loads(text)
        results_path = path.parent / "results.json"
        if episode.get("id") in seen or not results_path.is_file():
            continue
        results = load_json(results_path)
        participants = episode.get("participants") or []
        ours = [p["position"] for p in participants if p.get("policy_version_id") == version_id]
        theirs = [p for p in participants if p.get("policy_version_id") != version_id]
        if not ours or not theirs or len(ours) != len(participants) // 2:
            continue  # only whole-team matchups (8 v 8) count
        scores = results.get("scores") or []
        our_glory = max(scores[position] for position in ours)
        their_glory = max(scores[p["position"]] for p in theirs)
        opponent = f"{theirs[0].get('policy_name')}:v{theirs[0].get('version')}"
        outcome = min(1.0, max(0.0, 0.5 + (our_glory - their_glory) / MARGIN_DIVISOR))
        won = str(results.get("outcome")) == str(ours[0] % 2)
        seen[episode.get("id")] = (opponent, outcome, won)
    if not seen:
        return {"episodes": 0, "opponents": []}
    grouped = defaultdict(list)
    for opponent, outcome, won in seen.values():
        grouped[opponent].append((outcome, won))
    opponents = []
    for opponent, rows in sorted(grouped.items(), key=lambda item: -len(item[1])):
        values = [outcome for outcome, _ in rows]
        mean = sum(values) / len(values)
        spread = math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1)) if len(values) > 1 else 0.0
        half = 1.96 * spread / math.sqrt(len(values))
        opponents.append({"opponent": opponent, "games": len(rows), "wins": sum(won for _, won in rows),
                          "mean_outcome": round(mean, 3), "ci95": [round(mean - half, 3), round(mean + half, 3)]})
    return {"episodes": len(seen), "opponents": opponents}


# ---------------------------------------------------------------- build model

def load_build(build_id: str, upload_records: dict, evidence: dict, telemetry_overrides: dict,
               episode_root: Path, report: pw_cli.Report) -> dict:
    directory = COMPILED / build_id
    if not (directory / "work_order.json").is_file():
        valid = sorted(path.name for path in COMPILED.iterdir() if (path / "work_order.json").is_file())
        raise pw_cli.UsageError(f"unknown build {build_id}", valid=valid)
    order = load_json(directory / "work_order.json")
    mapping = load_json(directory / "map.json")
    version = load_json(directory / "version.json")
    build_report = load_json(directory / "report.json")
    upload = upload_records.get(build_id, {})
    histories = component_histories(build_id, upload_records, evidence)

    root = telemetry_root(build_id, telemetry_overrides)
    metrics = activation_metrics(root, mapping, report) if root else None
    guesses = defaultdict(list)
    for guess in build_report.get("guesses", []):
        guesses[guess["component"]].append(guess)

    components = []
    for component_id, data in order["components"].items():
        if component_id.startswith("ST."):
            continue
        unit = directory / "units" / f"{component_id}.bas"
        components.append({
            "id": component_id, "kind": kind_of(component_id), "fields": data["fields"],
            "uses": data["uses"], "status": order["units"].get(component_id),
            "code": unit.read_text() if unit.is_file() else None,
            "guesses": guesses.get(component_id, []), "history": histories.get(component_id, []),
            "metrics": (metrics or {}).get("components", {}).get(component_id)})
    rules = []
    for rule in sorted(mapping["rules"], key=lambda r: -r["priority"]):
        role_set = rule.get("role_set")
        seats = mapping.get("roles", {}).get(role_set, {})
        # {"squad=ring": [0, 1, 2, ...]}: the role a rule is limited to, and the seats holding it.
        roles = {f"{role_set}={name}": seats.get(name, []) for name in rule["roles"]} if rule.get("roles") else None
        condition = rule["condition"] if rule["condition"] != "ALWAYS" else None
        rules.append({"id": rule["id"], "kind": "R", "priority": rule["priority"],
                      "condition": condition if isinstance(condition, str) else None,
                      "capability": rule["capability"], "roles": roles, "status": order["units"].get("ST.rules"),
                      "uses": ([condition] if isinstance(condition, str) else []) + [rule["capability"]],
                      "metrics": (metrics or {}).get("components", {}).get(rule["id"])})
    strategy_sections = {component_id: order["components"][component_id]["fields"]
                         for component_id in ("ST.roles", "ST.rules", "ST.commitment") if component_id in order["components"]}
    runtime = {name: (directory / "units" / f"{name}.bas").read_text()
               for name in ("runtime.main", "runtime.lib", "generated.tables")
               if (directory / "units" / f"{name}.bas").is_file()}
    return {
        "id": build_id, "ref": upload.get("policy_ref"), "version_id": upload.get("policy_version_id"),
        "uploaded": (upload.get("date") or "")[:10] or None, "created": order["created"][:16].replace("T", " "),
        "commit": order["source_commit"][:8], "subject": commit_subject(order["source_commit"]),
        "intent": order.get("intent"), "previous": order.get("previous_build"),
        "engine": order["engine"], "compiler": {k: version["compiler"].get(k) for k in ("agent", "model")},
        "status": build_report.get("status"),
        "gates": {gate: {"passed": result.get("passed")} for gate, result in version.get("gates", {}).items()},
        "gate_detail": {gate: result.get("summary") for gate, result in version.get("gates", {}).items()
                        if gate in ("G3", "G4")},
        "budget": load_json(directory / "budget.json") if (directory / "budget.json").is_file() else None,
        "thesis": thesis(order), "components": components, "rules": rules, "roles": mapping.get("roles"),
        "commitment": mapping.get("commitment"), "strategy": strategy_sections,
        "telemetry": {k: v for k, v in metrics.items() if k != "components"} if metrics else None,
        "hosted": hosted_results(upload.get("policy_version_id"), episode_root),
        "runtime": runtime, "policy": (directory / "policy.bas").read_text(),
    }


def thesis(order: dict) -> dict:
    """Title and introduction of STRATEGY.md at the build's source commit (the 'Reading aid' prose)."""
    result = subprocess.run(["git", "-C", str(LAB), "show", f"{order['source_commit']}:{order['source_path']}"],
                            capture_output=True, text=True)
    text = result.stdout
    title = next((line[2:] for line in text.splitlines() if line.startswith("# ")), "")
    intro = text.split("\n## ", 1)[0].split("\n", 1)[1].strip() if "\n## " in text else ""
    return {"title": title, "intro": intro}


def render(builds: list[dict], fragment: bool = False) -> str:
    """The page. A fragment omits the document skeleton (the claude.ai Artifact publisher adds its own)."""
    payload = json.dumps({"builds": builds}, separators=(",", ":")).replace("</", "<\\/")
    page = TEMPLATE.read_text(encoding="utf-8").replace("/*__STRATEGY_DATA__*/null", payload)
    if fragment:
        return page
    return ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
            '</head>\n<body>\n' + page + '\n</body>\n</html>\n')


def run_cli(args, report: pw_cli.Report):
    upload_records = uploads()
    build_ids = args.build or ([list(upload_records)[-1]] if upload_records else [])
    if not build_ids:
        raise pw_cli.UsageError("no --build given and strategy/compiled/uploads.jsonl is empty")
    overrides = {}
    for item in args.telemetry or []:
        build_id, _, path = item.partition("=")
        overrides[build_id] = path
    evidence = lineage_evidence()
    episode_root = Path(args.episodes) if args.episodes else LAB / "episode_data"
    builds = []
    for build_id in build_ids:
        builds.append(load_build(build_id, upload_records, evidence, overrides, episode_root, report))
        report.counts["processed"] += 1
    out = Path(args.out) if args.out else pw_cli.default_out("strategy_view", "strategy.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(builds, fragment=args.fragment), encoding="utf-8")
    report.output(out)
    return {"builds": [{"id": b["id"], "ref": b["ref"], "components": len(b["components"]),
                        "telemetry": b["telemetry"], "hosted_episodes": (b["hosted"] or {}).get("episodes")}
                       for b in builds]}


def build_parser() -> pw_cli.ArgumentParser:
    parser = pw_cli.ArgumentParser("pw_strategy_view", __doc__, examples=[
        "uv run python paintbot_pw_lab/tools/pw_strategy_view.py --build e42b7834-1 --build 593d9c1a-1 --json",
        "uv run python paintbot_pw_lab/tools/pw_strategy_view.py --build e42b7834-1 --telemetry e42b7834-1=/tmp/pwi --out /tmp/view.html"])
    parser.add_argument("--build", action="append",
                        help="compiled build id (repeatable; the first is shown first). Default: the latest upload")
    parser.add_argument("--telemetry", action="append", metavar="BUILD=DIR",
                        help="seat-log recordings for a build (pw_intent record output)")
    parser.add_argument("--episodes", help="hosted episode root (default paintbot_pw_lab/episode_data)")
    parser.add_argument("--fragment", action="store_true",
                        help="write the page without <html>/<head>/<body> (for publishing as a claude.ai Artifact)")
    parser.add_argument("--out", help="HTML path (default paintbot_pw_lab/analysis/strategy_view/strategy.html)")
    return parser


def main(argv: list[str] | None = None) -> int:
    return pw_cli.run(build_parser(), run_cli, argv)


if __name__ == "__main__":
    sys.exit(main())
