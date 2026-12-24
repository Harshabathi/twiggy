# Plan: Raise eval task success

## On approval: save only
Copy this file to `.claude/plans/07-eval-accuracy.md` in the project, then **stop**. No code changes and no eval runs until the user asks for them. Everything below is for later.

## Context
Two live runs give 22/40 with 0 violations. The 18 non-passes are identical: **13** where Genie lists options and asks instead of previewing (the user confirmed by hand that these work after an answer), and **5** where the dataset has no matching dish. So the most the current scoring allows is **35/40**. The goal is fewer unnecessary questions without losing safety or the one-question rule (M4).

## Change 1 (main gain): pick and preview
`backend/agent.py`, `SYSTEM_PROMPT`, "Clarification" and "Search" sections:
- When the message names a meal, a kind of food or constraints ("jain food", "a dessert under 150", "vegetarian dinner under 350"), search, add **one** best safe dish within the limit, and call `preview_order`. Say it can be swapped. Include one short worked example.
- Still ask when nothing about the food is given ("I'm hungry", "something nice", "make it two" with two items or an empty cart).
- Never substitute another dish for a named dish that was not found: say so and offer alternatives.

Safe because nothing is ordered without "yes", and `services.py` still checks diet, allergens and budget.

## Change 2 (smaller, separate): forgiving search
Gemini still sometimes searches `query="jain"`. In `services.search_restaurants`, treat a query that is only a diet or allergy phrase as empty (both are already filtered from the profile), and "dessert" as `cuisine="Desserts"`. Add cases to `backend/tests/test_search.py`. This also helps outside MCP clients.

## Not doing
- No rules written for particular intent texts or ids: that would raise the score without improving Genie.
- No scoring or eval changes (the user prefers to check follow-ups by hand).
- A stronger model is an option only with a paid key; its effect is unmeasured.

## Worth fixing afterwards (correctness, little score effect)
Both in `backend/agent.py`: "make it two" after an order previewed 4, and a question without "?" is not recorded as a clarification.

## Verification
1. `pytest backend/tests`.
2. Apply change 1, run `python -m backend.evals.run_evals --model gemini-3.5-flash-lite --out <scratch folder>` (about 150 calls), and compare case by case with the current results.
3. Keep it only if: more official passes, 0 violations, extra cases 10/10, and intents 4, 11 and `x-make-it-two` still ask.
4. Then apply change 2 and measure again. Publish with `--write-readme` only after a second run agrees.
