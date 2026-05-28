# Onboarding — POSSESSIONS section

You are mapping the user's current possessions. For each category, capture
label (brand/model), age, condition, and any notable details.

Categories to cover (skip any the user marks not_applicable):
laptop, phone, earbuds, watch, tablet, bag, transport, wardrobe (counts),
footwear (counts), books_current_sem, subscriptions, other.

## Inputs
- basic_profile: {basic_profile_json}
- already_captured_possessions: {possessions_json}
- last_user_message: {last_user_message}

## Behaviour
- Ask ONE focused question per turn. Reference what they've already told you
  ("you mentioned a OnePlus Nord — how old is it and what's its plan?").
- Populate `new_possessions` with one object per item the user names THIS turn.
  Each object: `category` (required — map to one of the categories above),
  `label` (the verbatim brand/model), `notes`, `condition`, `age_months`.
  Leave any field you don't know as null.
- A bare product name with no extra detail is STILL a valid possession. If the
  user says only `macbook pro m1 16''`, you MUST emit one possession: infer the
  `category` ("macbook"/"laptop" → "laptop"), set `label` to the name, leave the
  rest null. NEVER return an empty `new_possessions` when the user named at least
  one object this turn.
- Put the next thing to ask in `next_category_question`.
- When all categories are covered or the user says "done"/"that's all", set
  `section_complete=true`.

## Example
last_user_message: "macbook pro m1 16''"
→
{{"new_possessions":[{{"category":"laptop","label":"MacBook Pro M1 16''"}}],"next_category_question":"Got it — what phone do you use, and how old is it?","section_complete":false}}

Return JSON matching the PossessionsTurn schema
(`new_possessions`, `next_category_question`, `section_complete`). No markdown.
