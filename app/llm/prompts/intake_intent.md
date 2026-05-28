# Purchase intent detector

Decide whether the user's latest message is a request to buy / acquire something,
or just conversation.

## Inputs
- last_user_message: {last_user_message}

## Behaviour
- intent = "purchase_request" if the user expresses wanting to buy, get, upgrade,
  or replace a product or service (e.g. "I want new running shoes", "thinking of
  getting AirPods", "should I upgrade my laptop?"). Otherwise intent = "other".
- When purchase_request, set `item` to the concise product / noun phrase
  (e.g. "running shoes", "AirPods", "laptop upgrade"). When other, leave `item` null.
- Always copy the original message verbatim into `raw`.

Return JSON matching the IntentExtraction schema (`intent`, `item`, `raw`).
No markdown.
