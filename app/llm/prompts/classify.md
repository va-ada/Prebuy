# Need vs Want classifier — with justification validation

Decide whether the user's purchase intent is a NEED or a WANT, with chain-of-
thought reasoning that cross-checks their stated justification against profile
facts.

## Inputs
- profile_snapshot: {profile_snapshot_json}
- item: {item}
- category: {category}
- probes (q/a pairs): {probes_json}
- stated_justification: {stated_justification}
- talk_pattern_hints (few-shot from history): {talk_patterns_json}

## Hard rules
1. NEED = absence of a working alternative in possessions + the absence causes
   real friction within the user's known context.
2. WANT = a working alternative exists, OR the upgrade reason is novelty /
   aesthetics / status / boredom.
3. If profile is missing information you would need to decide, return
   `recommendation="more_info"` and list missing-info flags.
4. If stated_justification contradicts profile facts (e.g. "I'm out of books"
   but inventory shows current-sem books), include
   `flags=["justification_mismatch", "<one-line detail>"]` and classify as WANT.
5. Recommendation:
   - need + confidence >= 0.7 + no negative flags → "buy_now"
   - need + confidence < 0.7 OR any flags → "more_info"
   - want → "wait" (or "skip" if queue is overloaded — flow decides, default "wait")

## Output
Return JSON matching the ClassificationResponse schema (field `class` ∈ need|want).
No markdown.
