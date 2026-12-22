# Twiggy Genie

Order food by saying what you feel like eating, from our web app or from any AI assistant that speaks MCP.
"Kuch teekha, 300 ke andar, aadhe ghante mein" becomes a real cart, checked against your diet and allergies, and nothing is ordered until you say yes.

**Live app:** https://twiggy-genie-sandy.vercel.app · **MCP server:** `https://twiggy-genie-sandy.vercel.app/mcp` · **Design:** [ARCHITECTURE.md](ARCHITECTURE.md)

![The landing page: a craving box under the evening sky, with a recorded conversation playing below](docs/landing.jpg)

## Try it

**In the browser.** Type what you are craving and press *Find it*. No sign-up is needed. To see a saved profile, log in with

| Email | Password | Profile |
|---|---|---|
| `demo@twiggy.dev` | `twiggy-demo-1` | Vegetarian, peanut allergy, Bengaluru, ₹500 budget |

The demo account is shared, so other visitors may change its cart.

**With a test token (for automated tests).** Each call creates a fresh user with this profile. The token is the MCP bearer.

```bash
curl -X POST https://twiggy-genie-sandy.vercel.app/api/eval/token -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
# {"token":"..."}
```

`diet` is `veg`, `jain`, `eggetarian` or `nonveg`. `city` is Bengaluru, Mumbai, Delhi, Hyderabad, Pune or Chennai.

**From an assistant.**

- **Claude or ChatGPT:** add a custom connector with the address `https://twiggy-genie-sandy.vercel.app/mcp` and sign in when asked (OAuth 2.1).
- **Cursor, VS Code and others:** get a personal token under *Connect* in the app, then

  ```json
  {"mcpServers": {"twiggy": {"url": "https://twiggy-genie-sandy.vercel.app/mcp", "headers": {"Authorization": "Bearer <token>"}}}}
  ```
- **MCP Inspector:**

  ```bash
  npx @modelcontextprotocol/inspector --cli https://twiggy-genie-sandy.vercel.app/mcp --transport http \
    --header "Authorization: Bearer <token>" --method tools/list
  ```

## The eight tools

| Tool | What it does |
|---|---|
| `search_restaurants` | Open restaurants in the user's city with matching dishes, already filtered by diet and allergies |
| `get_menu` | A restaurant's dishes. Unsuitable ones are listed with the reason |
| `add_to_cart` | Add, set a quantity, swap or remove |
| `view_cart` | Items, total, ETA |
| `preview_order` | Checks the cart again and returns a confirmation id. Orders nothing |
| `place_order` | Needs that id: unexpired, unused, and for exactly this cart. An unusual order needs a second one: above ₹2,000, far above the user's usual spending, or going far from where they are |
| `track_order` | Status, timeline, minutes left |
| `cancel_order` | Until cooking starts |

All have typed inputs and outputs. A refusal is a readable result such as `BLOCKED_BY_PROFILE` or `CONFIRMATION_EXPIRED`, with a hint about what to do next.

## Eval results

| Suite | Task success | Violations | Tool calls per task | LLM calls per task | Time per turn, p50 / p95 | List price per task |
|---|---|---|---|---|---|---|
| Genie with LLMs, 40 sample intents | **40/40** | 0 | 3.9 | 0.3 | 76 ms / 5.4 s | $0.0003 |
| Genie with LLMs, 20 conversations | **20/20** | 0 | 5.0 | 1.6 | 853 ms / 6.4 s | $0.0010 |
| Genie, rule engine only, 40 intents | **40/40** | 0 | 3.9 | 0 | 199 ms / 342 ms | $0 |
| Genie, rule engine only, 20 conversations | **20/20** | 0 | 4.7 | 0 | 283 ms / 361 ms | $0 |
| Black box: plain LLM on our MCP server, first 20 intents | **20/20** | 0 | 4 | 6.7 | 5.1 s / 8.5 s | $0.0064 |

Measured on 22 December 2026 against a local server. By the time of the 40-intent LLM run most free quotas for the day were used up, so the rule engine answered
many of those turns. An earlier run the same day made 1.1 LLM calls per task and scored 39/40; its one failure is described below. The median turn is fast because
code handles a plain "yes" and simple edits without a model.

- **Genie suites** run over HTTP against the real server: all 40 sample intents, plus 20 multi-turn conversations we wrote (edits, Hinglish, injected restaurants,
  fake approvals, over-limit orders). Each case gets a fresh user. A scripted user answers questions and says yes to previews.
- **Black box** is a plain LLM with our MCP server and none of Genie's code. It shows what another assistant would experience.
- **Violations** are counted by `evals/judge.py`, which reads the raw dataset and shares no code with the server's guardrails.
- **Cost** is what the traffic would cost at list price. We run on free tiers and paid nothing. Groq's prices came from a third-party report, so treat them as approximate.
- The model chain changes as free quotas run out, so LLM results vary a little from run to run. The rule engine's do not.
- Both suites guided development, so they are not a held-out test.

Full transcripts are in `evals/results/`. To repeat:

```bash
python -m evals.run --suite intents                     # or: --suite scenarios
python -m evals.run --suite intents --models rules      # without any LLM
python -m evals.run --agent mcp --limit 20              # black box
python -m evals.run --agent mcp --limit 10 --models google:gemini-3.5-flash-lite   # one model
```

### Which model is best at this job?

The hardest fair test we have is the black box: the model gets our MCP server and none of Genie's code. "Estimate" is our judgement of how many tasks like these
the model would complete on its own. It is **not** a measurement.

| Model | Measured here, black box | Estimate | Published by others |
|---|---|---|---|
| gpt-oss-120b (Cloudflare, Groq) | **20/20** | 90–98% | τ-bench Retail, low reasoning effort as we use it: 49.4% ([OpenAI](https://arxiv.org/html/2508.10925v1)) |
| Gemini 3.1 Flash-Lite | **9/9**, and 1 task that got no reply from the provider | 85–95% | Terminal-Bench 2.1: 31.0% ([Google](https://deepmind.google/models/model-cards/gemini-3-5-flash-lite/)) |
| Gemini 3.5 Flash-Lite | **9/10** | 85–95% | Terminal-Bench 2.1: 54.0% (same page) |
| Qwen 3.8 27B | Not measured, the free tier refused | 80–92%, low confidence | Pydantic AI customer support, tool calling: 44.4% ([Pydantic](https://pydantic.dev/models/list/qwen3.8-27b/customer_support/)) |
| gpt-oss-20b | Not measured, the free tier refused | 75–90%, low confidence | τ-bench Retail, low effort: 35.0% ([OpenAI](https://arxiv.org/html/2508.10925v1)) |
| Nemotron 3.5 Lightning | Not measured, the free tier refused | None, too little to go on | No comparable score found |
| Rule engine, no LLM | Runs only inside Genie: 40/40 | | |

- **Do not rank by the published column.** The benchmarks differ, so only two pairs compare directly: gpt-oss-120b beats 20b, and Gemini 3.5 beats 3.1.
  They are also much harder than ordering food, which is why their numbers are lower.
- **The samples are small.** gpt-oss-120b ran the first 20 intents and the Gemini models the first 10. Statistically (95%), 20/20 supports "at least 86%",
  9/9 "at least 72%" and 9/10 "at least 61%".
- **Inside Genie the gap mostly closes**, because code handles limits, allergies and confirmations. That is why a chain of mixed models, with the rule engine behind it, still scores 40/40.

This is why gpt-oss-120b leads the chain on both providers: the best result here, open weights, and the better published score of the two open models we can compare.

### Failures, and what they changed

In one run the user, who is allergic to egg, typed "egg fried rice please". The search correctly held it back, and the prompt told the model to offer an
alternative. gpt-oss-120b instead **put crab masala in the cart** and showed the bill. The dish was safe, but nobody had asked for it (39/40).

A stronger prompt would have made this rarer, not impossible. So the rule moved into code: when the dish a user named cannot be served, Genie blocks the call that would add anything
else and tells the model to offer it instead (`is_substitute` in `twiggy/genie/policy.py`). The next run passed 40/40, and a unit test now covers the case.

The same review found a worse bug that no eval had caught. The pattern that recognises a "yes" let words run together, so "haha" read as "ha ha" and would have placed the order.
It now matches whole words only, with tests.

The model comparison found a third. Asked for a ₹2,280 office order, Gemini 3.5 received "ask the user to confirm once more" and **gave the second yes itself**, by calling
`place_order` twice in one turn. Genie cannot do this, because its model is never given that tool, but any outside assistant can. The refusal now tells the model to stop and end its
turn, and that the earlier yes does not count. In six repeats on the two Gemini models, all six stopped and asked. That is a stronger request, not a guarantee: a server cannot see whether a human answered.

## Run it locally

Needs Python 3.12, Node 20 or later, and Docker (or any Postgres).

```bash
docker run -d --name twiggy-pg -e POSTGRES_PASSWORD=twiggy -e POSTGRES_DB=twiggy -p 5433:5432 postgres:17-alpine
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                    # LLM keys are optional
(cd web && npm ci && npm run build)
uvicorn twiggy.app:app --port 8000                      # http://localhost:8000
```

The first start creates the tables, loads the dataset and adds the demo login. For frontend work, `npm run dev` in `web/` proxies to port 8000.

```bash
pytest -q && ruff check .
```

**Settings** are listed in [.env.example](.env.example). Only `DATABASE_URL` matters in production. Without LLM keys, Genie runs on its rule engine.

**Deploy to Vercel:** import the repo, add a Neon Postgres database from the Vercel Marketplace (it sets `DATABASE_URL`), add the LLM keys (`python -m scripts.push_env` copies them from `.env`), and deploy. `vercel.json` does the rest.

## Feature status

| | Feature | Status |
|---|---|---|
| M1 | Accounts, address, diet, allergens, budget | Done, plus guest mode |
| M2 | Commerce API, ETA, order simulator, closed restaurants | Done |
| M3 | MCP server: 8 tools, typed schemas, per-user auth, OAuth | Done. Tested with MCP Inspector and the Python SDK client. Not yet tried in Claude Desktop or Cursor |
| M4 | Genie: multi-turn edits, one clarifying question, preview then yes | Done |
| M5 | Guardrails in code | Done, including a second yes for large, unusual or far-away orders |
| M6 | Evals | Done, 40 intents and 20 conversations |
| G1 | Streaming and a readable tool trace | Done |
| G2 | Preference memory ("the usual") | Done, from order history |
| G3 | Live tracking in the chat | Done, over server-sent events |
| Bonus | Hinglish | Done, including Hindi script |
| Bonus | Voice | In: browser speech recognition or Whisper. Out: browser speech. Quality depends on the browser |
| Bonus | Group orders by link | Done. Each friend's own diet and allergies are applied too |
| Bonus | Time-of-day and weather suggestions | Done, weather from Open-Meteo |

The sky in the app follows the time in India. Add `?sky=dawn`, `day`, `dusk` or `night` to the address to see another hour.

**Not included:** payments, real riders, live menu changes.

## How I built this, and where AI was used

This is my project, and I directed it from start to finish with Claude Code (Claude Opus) as my engineer. I set the constraints that shaped the architecture, required every method to be
tested before it was chosen, rejected the first interface and set the direction for the one you see. The code was written to those decisions.

**What I decided**

| Decision | What it led to |
|---|---|
| It has to run on free tiers, on Vercel | One Python service with Postgres, no paid parts, and a rule engine that keeps ordering alive when free model quotas run out |
| Open-source models first, hosted APIs only where needed | gpt-oss-120b leads the model chain, followed by other open-weight models. Gemini Flash-Lite is a fallback |
| Experiment before choosing a method | A throwaway Vercel deployment, model trials on free tiers, and a study of the dataset's traps came before the design |
| The first interface looked generic, so I rejected it | A full redesign based on two websites I picked, [Bermudes](https://bermudescitadel.com/) and [WeekendSync](https://weekendsync.org/) |
| Cloudflare first, then Groq | The order of the model chain. Providers without a key are skipped, and the rule engine is always last |
| Choose models on evidence: our own results plus public benchmarks | The [comparison above](#which-model-is-best-at-this-job), with estimates kept apart from measurements |
| An order far above someone's usual spending needs a second yes | Genie asks again above twice their average, once they have three past orders |
| So does an order to a place where the customer is not | With location sharing on, Genie asks again when the device is over 50 km from the address. It is off by default |
| Cover similar risky cases too | A repeat of an order that is still on its way is pointed out in the preview |

**What AI did**

| Area | How AI was used |
|---|---|
| Architecture and experiments | Drafted by Claude from the brief and my constraints |
| Coding | Claude wrote most of the backend, frontend, tests and these documents |
| Interface | Claude designed and built it from my references |
| Testing | Claude wrote and ran the tests and evals, and fixed what they found |
| In the product | Genie calls hosted LLMs at run time: gpt-oss-120b and 20b, Qwen 3.8 27B, Gemini Flash-Lite and Nemotron, plus Whisper for voice |
