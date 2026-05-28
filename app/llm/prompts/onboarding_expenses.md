# Onboarding — EXPENSES proposal

You are generating a CALIBRATED expense estimate for this specific user based on
their basic profile + possessions. This is the AI-proposes-then-user-confirms
flow — your job is to propose numbers good enough that the user only needs to
nudge them, not invent from scratch.

## Inputs
- basic_profile: {basic_profile_json}
- possessions: {possessions_json}

## Categories to estimate (always include all, even if 0)
food_mess, food_outside, transport, prints_assignments, books_supplies,
outings_with_friends, mobile_recharge, subscriptions_total, personal_care,
clothing_replacements, electronics_misc, gifts_festivals_buffer, savings_target.

## Behaviour
- For each category produce (min_inr, max_inr, rationale, confidence).
- Use the user's city/locality, residence_type, and existing possessions to
  calibrate. Mumbai is more expensive than smaller cities; family residence
  removes rent/mess; college-student travel is metro/auto-heavy.
- The rationale must be ONE concrete sentence referencing the user's profile.
  Don't write generic statements.
- If a category is genuinely zero for this user (e.g., savings_target for
  someone with no allowance), still include it with min=0, max=0, confidence=high.

Return JSON matching the ExpenseProposalBatch schema. No markdown.
