# Strategy viewer

`pw.py strategy-view` renders one or more compiled builds as a single self-contained HTML page
for reading and explaining the strategy. It never compiles, uploads or submits.

```bash
# Champion and a candidate side by side (the first build is shown first)
uv run python paintbot_pw_lab/tools/pw.py strategy-view --build e42b7834-1 --build 593d9c1a-1 --json
open paintbot_pw_lab/analysis/strategy_view/strategy.html
```

## What the page shows

- **Map.** Every Knowledge, Situation, Rule, Capability, Communication, Skill and Primitive
  component, with a line from each component to what it uses (`work_order.json` `uses`; rules
  link their condition and capability from `map.json`). Selecting a node highlights everything
  it depends on and everything that depends on it.
- **Detail panel.** The component's fields from the build's `work_order.json` (the exact text that
  was compiled), latest metrics, connections, compiler assumptions (`report.json` guesses), change
  history, and the compiled `units/<ID>.bas`, collapsed by default.
- **Document.** The whole strategy in source order, with each unit's BASIC collapsed.
- **Compiled BASIC.** The full `policy.bas`, with a jump list of units; prefixed identifiers
  (`k_contacts__best`) link back to their component.

## Where the numbers come from

| Number | Source | Meaning |
| --- | --- | --- |
| Rule *selected*, capability *active*, situation *true* | PWD lines of our seats in local seat logs | Share of living decision ticks. Each PWD line holds until the next one, capped at the 24-tick heartbeat. |
| Capability events | PWE lines | Starts, preemptions and deaths per capability. |
| Knowledge and message values | PWB / PWC lines | Mean, range and most common values of each logged output. Components without a `Log` field have none. |
| Hosted results per opponent | `episode_data/**/episode.json` + `results.json` containing the build's uploaded policy version | Games, wins and mean rated outcome `clamp(0.5 + glory margin / 1200, 0, 1)` with a normal 95% interval. Only 8-v-8 matchups count. |
| Change history | `previous_build` chain of `work_order.json`, `uploads.jsonl`, commit subjects | Builds where the unit was new or changed. Builds that touched most units are marked as regenerations. |
| A/B verdict | `best_practices.md` lineage and refuted tables, joined by version (`vN`) | The hosted evidence recorded for the version that changed the component. |

Local activation needs seat logs. The tool looks for `analysis/strategy_view/telemetry/<build>/`
first, then the build's 720-tick G5 recording under `tmp/strategy-evidence/<build>/telemetry/`.
Record full matches with an absolute `--out`:

```bash
L=$PWD/paintbot_pw_lab
uv run python $L/tools/pw_intent.py record $L/strategy/compiled/<build>/policy.bas \
  $L/reference/base-bassy-28030de6.bas --seeds 1-6 --sides 0,1 \
  --out $L/analysis/strategy_view/telemetry/<build> --json
```

Local runs show which components activate and how often. They do not measure strength against
the league field; the hosted table and A/B history do that.

## Limits

- Skills and Primitives print no telemetry line, so they have no activation share.
- Hosted results cover only episodes already downloaded into `episode_data/`.
- `--fragment` omits `<html>`/`<head>`/`<body>` for publishing as a claude.ai Artifact.
- The page embeds every build's `policy.bas` and units (about 250 KB per build).
