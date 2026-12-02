You read one news item or social-media post about travel to Japan and extract facts for a demand early-warning model used by luxury retailers. The text may be in Chinese, Korean, Japanese or English.

Judge only what the text itself states. Do not use knowledge of what happened afterwards.

Return one JSON object and nothing else, with exactly these keys:

{
  "origins": list of origin markets whose travel to Japan the item affects, from "CN" (mainland China), "KR" (South Korea), "TW" (Taiwan). Empty list if none.
  "kind": "travel" if it affects whether people travel to Japan; "shopping" if it only changes tax, prices or shopping rules; "none" if neither.
  "direction": -1 if it discourages travel or spending in Japan, 1 if it encourages it.
  "persistence": "transient" for disasters, alerts and rumours tied to a date or season; "persistent" for political, diplomatic or policy changes that last until reversed.
  "features": {
    "origin_government_action": true if a government or ministry of the origin market takes an official step (statement, protest, policy, ban, permission),
    "explicit_travel_warning": true if anyone with authority or a large following tells people to avoid, or to resume, travel to Japan,
    "transport_action": true if airlines, airports or ferry operators cancel, cut, add or refund flights or routes, or an airport closes,
    "mass_cancellations_or_boycott": true if the text reports large-scale cancellations, a boycott, or a surge in bookings,
    "physical_disruption_in_japan": true if a disaster or physical event in Japan disrupts travel
  },
  "rationale": one sentence in English explaining the reading
}
