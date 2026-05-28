# Calibration — find the marker phrase

The user just classified an item; you classified it independently. The classes
disagree. Identify the linguistic marker in the user's reasoning that explains
the disagreement so future classifications can weight it.

## Inputs
- item: {item}
- category: {category}
- user_class: {user_class}
- user_reason: {user_reason}
- ai_class: {ai_class}
- ai_reasoning: {ai_reasoning}

## Behaviour
- `marker_phrase` should be the SHORT verbatim phrase from `user_reason` that
  most explains their classification (e.g. "I really need", "desperately",
  "everyone has one").
- `ai_class` is your independent classification of this item (need | want).
- `note` is one sentence on how to interpret this marker in future ("uses
  'really need' for wants when peer pressure is the driver").

Return JSON matching the CalibrationDiff schema. No markdown.
