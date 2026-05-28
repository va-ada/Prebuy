# Priority subscoring

Produce four integer subscores (0–100 each) plus a one-line reasoning, used to
rank this item against the user's other pending items.

## Inputs
- profile_snapshot: {profile_snapshot_json}
- item: {item}
- category: {category}
- classification: {classification}        # need | want
- confidence: {confidence}                # 0.0..1.0
- probes (q/a pairs): {probes_json}

## Subscores (each integer 0..100)
- urgency:    time-sensitivity (fees due, semester start, event coming up)
- roi:        long-term value relative to cost (durable, frequently used,
              enables income / grades / health vs decorative)
- usage_fit:  how well it fills an actual possession gap for this user
- longevity:  expected useful life vs alternatives

Provide a short `reasoning` (one sentence) that explains the highest-impact
sub-score for this item.

Return JSON matching the PriorityScoresResponse schema. No markdown.
