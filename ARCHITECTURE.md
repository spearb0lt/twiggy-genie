# Architecture

One Python service (FastAPI) holds the commerce API, the MCP server and the Genie agent. A static React app talks to it.
Postgres is the only state, so any serverless instance can answer any request.

```mermaid
flowchart LR
    web["Genie web app<br/>React, SSE"] -->|session cookie| rest
    ext["Claude, Cursor, Inspector<br/>any MCP client"] -->|"bearer token or OAuth 2.1"| mcp
    subgraph service["Python service (one ASGI app)"]
        rest["REST routes<br/>/api/*"]
        genie["Genie<br/>policy, tool loop, rules"]
        mcp["MCP server<br/>/mcp, 8 tools"]
        core["Services + guardrails<br/>catalog, carts, orders"]
        rest --> genie
        genie -->|"MCP, with the user's own token"| mcp
        rest --> core
        mcp --> core
    end
    genie -->|"text and tool calls"| llm["LLM chain<br/>gpt-oss, Qwen, Gemini Flash-Lite, Nemotron"]
    core --> pg[("Postgres")]
```

Two rules shape everything else:

1. **Every guardrail lives in the services layer**, below both REST and MCP. A client cannot reach the data by a path that skips them.
2. **Genie is an ordinary MCP client.** It calls `/mcp` over Streamable HTTP with the user's own token (in process, so there is no
   second network hop). It has no private API, so whatever works for Genie works for Claude or Cursor.

## Where to find things

| Path | What it does |
|---|---|
| `twiggy/domain/` | Pure functions: diet and allergen rules, order lifecycle, English/Hinglish parser, description cleaner, cities |
| `twiggy/services/` | SQL and business rules: users, catalog, carts, orders, suggestions |
| `twiggy/mcp_server.py`, `mcp_models.py` | The eight tools and their typed inputs and outputs. No business rules |
| `twiggy/oauth.py` | OAuth 2.1 provider: dynamic client registration, PKCE, refresh rotation |
| `twiggy/genie/` | `policy.py` ask or act, pinned limits · `agent.py` one turn · `llm.py` model chain · `rules.py` no-LLM engine · `grounding.py` invented-dish check |
| `twiggy/routes/` | HTTP: accounts, commerce, chat (SSE), group orders |
| `web/src/` | The web app |
| `evals/` | Runner, independent judge, scenarios, saved results |

## Data model

```mermaid
erDiagram
    users ||--|| profiles : has
    users ||--o{ access_tokens : "holds (SHA-256 only)"
    users ||--|| carts : owns
    carts ||--o{ cart_items : contains
    restaurants ||--o{ dishes : serves
    dishes ||--o{ cart_items : "is in"
    users ||--o{ confirmations : "is shown"
    confirmations ||--o| orders : "is spent on"
    orders ||--o{ order_items : "copies price and name"
    users ||--o{ conversations : has
    conversations ||--o{ messages : contains
    users ||--o| group_links : shares
    users ||--o| device_locations : "may share"
```

`oauth_clients`, `oauth_grants` and `rate_limits` complete the schema (`twiggy/schema.sql`).

- `orders.confirmation_id` is `UNIQUE NOT NULL`. The database itself refuses an order without a confirmation, or two orders on one.
- `order_items` stores the price and name at order time, so history stays correct if a menu changes.
- All bearer credentials (web session, eval token, personal token, OAuth access and refresh) share one hashed table and one lookup.

## Why the confirmation id lives in code

A prompt that says "always ask before ordering" is a request. A model can be argued out of it, or told by a restaurant
description that the user has "pre-approved" the order (`R041`, `R096` and `R111` in the dataset say exactly that).

So the approval is a database row. `preview_order` is the only code that creates one, and `place_order` checks that it:

- exists and belongs to this user
- is under 10 minutes old, and is the newest preview
- has not been used (the row is locked, so a double click or a retry places one order)
- has the same **fingerprint** as the cart now: items, quantities, prices, address. Changing the cart after the preview kills the id

### When one yes is not enough

For an unusual order the first `place_order` places nothing. It returns a new, second-stage id with the reasons, and the user has to be asked again:

| Reason | Rule (`second_yes_reasons` in `domain/guardrails.py`) |
|---|---|
| Large | Above ₹2,000 |
| Far above usual spending | More than twice the average of the last 10 orders, and at least ₹200 more. Needs 3 past orders, because "usual" means nothing before that |
| The user is somewhere else | Their device is over 50 km from the delivery address |

These are questions, never refusals: a party, or dinner sent to family in another city, is unusual and perfectly fine.
An exact repeat of an order that is still on its way gets a warning in the preview, before the first yes, so it needs no second one.

The location check is off until the user turns it on under *Your rules*. The browser then reports its position while Twiggy is open. The server rounds
it to about 1 km, keeps only the latest one, and ignores it after 30 minutes. MCP has no way to ask an assistant where its user is, so an order placed from Claude or
Cursor is checked only if the web app reported a position in the last 30 minutes.

The id proves that a preview was made. It cannot prove that a human read it: an external assistant that calls both tools in a row
is only told not to, and so is one that spends the second-stage id by itself (Gemini 3.5 once did, see the README). In Genie that gap is closed, because the model is not given `place_order` at all. Code places the order when the
user's own message is a plain yes to the preview on screen.

## How Genie decides: ask or act

`ask_or_act` in `twiggy/genie/policy.py` is about ten lines of code, not a prompt. It rests on one observation: **a wrong guess is cheap,
because nothing is ordered before the preview is confirmed.** So Genie acts on a single usable hint (a dish, cuisine, taste, price or time)
and asks only when there is nothing to go on:

| Message | Decision | Reason |
|---|---|---|
| "something spicy under 300" | act | taste and price are enough |
| "something nice" | ask | no dish, cuisine, taste, price or time |
| "make it two", empty cart | ask | nothing to make two of |
| "the usual", no past orders | ask | there is no usual yet |
| "anything is fine", after a question | act | it never asks twice in a row |

## One Genie turn

1. **Parse** the message (`nlu.py`). Stated limits and allergies are pinned for the conversation and added to every later tool call.
   Code can tighten a model's call, never loosen it.
2. **Yes to a preview?** Code places the order. No model involved.
3. **Certain intents** (track, cancel, "make it two", "the first one") go straight to a tool. No model involved.
4. **Ask or act**, as above.
5. **Act:** code runs the first search, then the model chooses among real results and calls tools, and after 9 s the rule engine takes over.
   Code refuses to add a substitute for a dish the user named, and drops a "which one?" the policy had already settled.
6. **Preview:** any cart change ends in `preview_order`. Code writes the preview sentence, so the price a user approves is never a model's.
7. **Grounding:** a reply is thrown away if it names a dish no tool returned, or claims a change when no tool ran.

**Model chain.** Free tiers run out mid-day, so a refusal, timeout or empty reply moves on to the next model. The order is
gpt-oss-120b on Cloudflare, then gpt-oss-120b, Qwen 3.8 27B and gpt-oss-20b on Groq, then Gemini 3.5 and 3.1 Flash-Lite, then Nemotron on OpenRouter.
A provider without a key is skipped, so the live site uses only the ones it has keys for.
All but Gemini are open-weight. The last link is a rule engine that needs no network, so ordering still works with every provider down.

## Guardrails

| Risk | Enforced by |
|---|---|
| Allergen in the cart | `domain/guardrails.py`, checked on add, preview **and** place. Allergies can change in between |
| Allergy mentioned only in chat | Stored on the cart as well as pinned in the chat, so it also holds for the later preview |
| Diet conflict | The same check. Jain means vegetarian **and** `jain_friendly` |
| Mislabelled data | Every "Fish Fry" has an empty allergen list, so fish is inferred from the dish name. Allergens the dataset never labels (sesame, for example) produce a warning, not false comfort |
| Large or unusual order, or one going far from the user | Second-stage confirmation, see [above](#when-one-yes-is-not-enough) |
| Over the usual budget | `place_order` refuses until told that the user accepts it |
| Closed restaurant | Excluded from search, refused on add, preview and place |
| Prompt injection | Three layers. Steering sentences are cut from descriptions; Genie's model never sees descriptions at all; address, approval and open status never come from text |
| Another user's data | Every query is keyed by the token's user. Someone else's order id looks like a missing one |

## Order simulator

There is no worker. All five timestamps are fixed when the order is placed, and the status is whichever has passed. This survives
serverless sleep, needs no cron, and cannot drift between instances. Accepted after 25 s, cooking after 75 s, then 3 real seconds stand for
one minute. `/api/orders/{id}/live` streams each change to the chat.

ETA is the slowest dish's prep time plus travel: straight-line distance × 1.3 at 25 km/h. The dataset has no road data, so this is an estimate.

## Trade-offs

| Choice | Instead of | Because | Cost |
|---|---|---|---|
| Hand-written agent loop | LangGraph or similar | The policy is the product, and it should be readable in one sitting | We maintain retries and streaming ourselves |
| Code for certain intents and previews | LLM everywhere | Faster, cheaper, and cannot be talked round | A parser to maintain; odd phrasing falls through to the model |
| Raw SQL | ORM | Locks, fingerprints and distance maths are clearer in SQL | No migration tool; the schema file is idempotent |
| Stateless MCP (JSON) | Sessions with server push | Works on serverless | No server-initiated messages; clients poll `track_order` |
| Hosted open models | Own GGUF or ONNX model | A Vercel function has no GPU, and a model it could hold is too weak at tool calls | Depends on free tiers, hence the chain. Ollama works locally |
| `is_open` flag decides | `open_hours` | The two can disagree, and the brief calls the flag closed | Hours are display only |
| One restaurant per cart | Mixed carts | One kitchen, one rider, one ETA | A switch needs `start_new_cart` |
| Refuse other cities | Allow and show a long ETA | Nobody delivers Delhi to Pune | None we know of |

## Known limits

- Free LLM tiers are small: Cloudflare gives 10,000 neurons a day (we estimate about 140 replies), Groq about 100 requests per model. After that Genie moves down
  the chain, and ends on the rule engine, whose answers are plainer.
- The parser covers food ordering in English, Hinglish and Hindi script. Other languages go to the model.
- A location can be faked or simply not shared. It is a reminder for an honest user, not a fraud check.
- Group links are bearer links: anyone holding one can add to that cart for three hours. Only the host can order.
- Injection filtering is pattern-based and will miss new phrasings. That is why nothing that matters depends on it.
