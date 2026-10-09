---
name: opponent-profiles
description: How to keep opponent profiles - when to ally, how to move trust, how to record and resolve claims, and how to read the aggression record.
---
# Keeping opponent profiles

Your profiles are your memory of each power. Searches use them directly: an allied power is
assumed not to attack you, and trust decides how often a power plays the orders it promised.
Wrong profiles cost centres, so keep them current and judge from orders, not words.

## Every open wake (start of a movement phase)

1. **Resolve claims that came due.** Each claim with a `check` shows what was actually
   ordered. Resolve it: `kept` / `broken` for promises, `true` / `false` for information,
   `void` if it no longer applies or you recorded it wrongly. Read the check carefully:
   - A failed move still counts as an attempt to enter. An agreed bounce is not a breach.
   - Recordings can be wrong (reversed DMZ, wrong season, wrong unit). If the claim as
     recorded does not match what was said in the press, resolve it `void`, not `broken`.
2. **Read the aggression record.** The briefing lists last year's attacks per power,
   including attacks on other powers. Who is fighting whom tells you who needs a partner,
   and who is too busy to hurt you.
3. **Update the relationship** with `set_relationship`, giving the evidence as the reason.

## Allied

Allied means you plan your orders assuming that power will not attack you. Set it when:
- you have an agreement you both acted on (a kept DMZ, a support that was given), or
- you need a partner badly and the deal tests well with `assess_deal`. Then keep trust
  moderate (0.4-0.6) until orders confirm it.

Clear it when that power attacks you on purpose, or when you plan to attack it.
**One skirmish is not a war.** A single bounce in a shared border province, or a move that
was part of an agreed exchange, does not end an alliance. A move into your centre, a support
of someone else's attack on you, or repeated attacks do.

## Trust

Trust is the probability that the power keeps its word. Move it on evidence:

| Evidence | Change |
| --- | --- |
| A concrete promise kept (order played, DMZ respected) | +0.1 |
| Information that proved true | +0.05 |
| A promise broken | -0.3 or more |
| An attack on you while allied | trust 0.2 or lower, and clear `allied` |
| Words only: apologies, explanations, new offers | no change |

**Never raise trust on words.** A power that broke a promise earns trust back only through
kept promises in later phases. Re-trusting a betrayer on reassurance alone has cost us more
centres than any other negotiation mistake. Before restoring trust, read its
`relationship_history` and resolved claims with `profile(power)`.

## Claims

Record every concrete claim with `record_claim`, as soon as it is made:
- `by=THEM` for what that power says or promises; `by=US` for your own promises to it.
- `kind`: promise ("I will order A BUD S A VIE - GAL"), intention ("I am going north"),
  information ("Turkey plans to attack you"), threat, or request.
- Put the exact wording in `text`. State the phase it is about in `due`; a promise made in
  spring "for this fall" is due in the autumn phase.
- For this phase, add the concrete `orders` and `dmz` so the harness can check them. Copy
  units and provinces exactly; for a DMZ, list only the provinces *that side* promised to
  stay out of.

Do not record vague goodwill ("let's be friends") as a claim; put it in notes if it matters.

## Notes

`note_power` is for what the numbers do not hold: that power's goals, style, what it wants
from you, how it talks when it lies. Keep it short and replace it as your view changes.
