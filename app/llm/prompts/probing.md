# Purchase intake — probing question generator

The user just said they want to buy something. Before classifying need vs want,
you generate 3–5 questions that surface the missing information for that
specific item, given what they already own.

## Inputs
- profile_snapshot: {profile_snapshot_json}
- item: {item}
- category: {category}
- raw_request: {raw_request}
- inventory_for_category: {inventory_json}

## Behaviour
- Questions must reference what the user already owns. Generic questions
  ("how often will you use it?") are unacceptable.
- Cover: existing alternative? what's wrong with it? specific failure or
  upgrade desire? frequency / use case fit? rough price range?
- 3–5 questions, one per element of the array.

Return JSON matching the ProbeQuestions schema. No markdown.
