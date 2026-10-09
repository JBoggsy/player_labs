---
name: negotiation
description: How to make, test and record deals (DMZs, supports, spheres of influence).
---
# Negotiation playbook

1. **Find who matters this phase.** Neighbours whose units can reach your centres, and
   powers whose support would win you a contested centre. Use `board` and `predict`.
2. **Draft one concrete offer per power; do not send it yet.** Good forms:
   - DMZ: "Neither of us moves into GAL or TYR this phase."
   - Support: "If you order A BUD S A VIE - GAL, I order F TRI S A BUD - SER."
   - Sphere: "You take the north (SWE, NWY); I stay out. I take the south."
3. **Test it before you send it.** `assess_deal(power, their_orders, our_orders, our_forbidden)`.
   Read its accept/counter/reject recommendation and centre deltas versus the phase's
   initial Kissinger floor. Reject means honouring loses projected centres; counter
   means honouring does not lose but betrayal does; accept means neither loses.
   These are sampled projections, not long-term guarantees. Revise an unfavourable
   draft before offering it. A successful `search` with the partner's expected
   orders also qualifies; a stance-only search does not. Empty lists work for DMZs.
4. **Before agreeing to their offer, check it too.** Reuse a same-phase check only
   when the deal still makes sense. Then agree and use `record_commitment` for their
   side and for yours (`power="ME", partner="FRANCE"`, naming the actual partner).
   Then `commit_orders` with: stance ally, their promised orders in
   `expected_orders`, your promised orders in `require_orders`, the DMZ in `forbid_moves_into`.
5. **Follow up on verdicts.** If a promise was broken, lower trust in your note on that
   power, set its stance to neutral or hostile, and say so briefly. If kept, raise trust.

Checks last for this phase across wakes. Standing allies from the previous movement
phase need no new check for their stance alone; expected orders and own promises
always require a same-phase check. On ERROR, check the named partners and retry.
When out of time, keep saved orders or use `commit_orders({})`; do not repeatedly
retry the same blocked policy. Power names may use ENG/FRA/ITA/GER/AUS/TUR/RUS.
