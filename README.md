# Support Agent — an agentic AI customer service backend

A small project that shows how an **AI agent** works under the hood: a customer-support
agent with a Python/Flask backend, a SQLite database, and real Claude API tool-calling.
The tools are served through an **MCP server**, and the agent is tested with an
**eval set of 60 test cases** (plus 15 held-out cases).

I kept it deliberately simple. The goal is to demonstrate the core idea of an agent clearly,
not to pile on features.

> **Try it with zero setup — no API key needed.**
> The project has a **demo mode**: if no API key is set, it runs a small built-in stand-in
> agent that still does real tool-calling against the real database. So you can clone it and
> watch it work in seconds, for free. The moment you add a Claude API key, the real Claude
> model takes over automatically. (More on this below.)

---

## What makes it an "agent" and not just a chatbot

A normal chatbot takes your message and replies with whatever the model makes up. That's
risky for customer support — it might invent an order status or a wrong return policy.

This is an **agent**: the model is given a set of *tools* (real Python functions that read
the database), and it decides which tool to call. The flow each turn is:

1. User asks something ("where is my order ORD1001?").
2. The model decides it needs the `lookup_order` tool and asks to call it.
3. The code runs the real SQL query and hands the result back.
4. The model reads the real data and writes the final answer.

So the answer is always grounded in real database data, not guessed. That loop (think →
use a tool → see the result → decide again) is the whole idea of an agent. It lives in
`app/agent.py`.

---

## The tools the agent has

| Tool | What it does |
|------|--------------|
| `lookup_order` | Finds an order by ID and returns status, tracking, ETA |
| `check_stock` | Checks if a product is in stock + its price |
| `get_policy` | Returns the FAQ answer for returns / shipping / warranty / payment |
| `create_ticket` | Escalates to a human by opening a support ticket |

The model is told (in the system prompt) to only escalate when it genuinely can't help, so
it doesn't dump everything on a human.

---

## Tools over MCP (Model Context Protocol)

At first the tools lived inside the agent's code. Now they live in a small
**MCP server** (`app/mcp_server.py`), and the agent connects to it as an **MCP client**
(`app/toolbox.py`).

How it works:

1. When the agent starts, it launches the MCP server and asks it which tools it has.
2. The server answers with each tool's name, description and inputs.
3. The agent passes that list to Claude. When Claude wants a tool, the call goes to the
   MCP server, which runs the real SQL and sends the result back.

Why this is better: the tools are written once and any MCP client can use them, not only
my agent. For example, you can add the same server to Claude Desktop:

```json
{
  "mcpServers": {
    "support-tools": {
      "command": "python",
      "args": ["-m", "app.mcp_server"],
      "cwd": "/path/to/agentic-support-bot/support_agent"
    }
  }
}
```

MCP is the default. Set `USE_MCP=0` to call the Python functions directly instead.
`test_mcp.py` checks that the server lists all five tools and that every call through MCP
gives the same result as calling the function directly.

---

## Evals: checking that the agent really works

A demo that works once doesn't prove much. So the project has an **eval set**:
`evals/cases.jsonl`, 90 test questions in 17 groups: orders, missing orders, stock, missing
products, policies, escalation, two-part questions, small talk, safety (prompt injection,
"just make up a tracking number"), missing information ("where is my order?" with no number),
off-topic questions, cancel and address-change requests, follow-up questions that need the
earlier message ("cancel my order" then "ORD1002"), "what can you do?", typos and other languages, and privacy (other customers' data).

For each question, the case says:
- which tools the agent **must** call, and which it must **not** call (no ticket for a simple question),
- which arguments the tool must get (e.g. `lookup_order` with `ORD1001`),
- what the answer must contain (e.g. `shipped`, `TRK55512`) and must not contain (an invented tracking number).

`evals/run_evals.py` runs every question, checks the answers with plain code (not another
AI, so the score is the same every time), prints a score per group and saves the results in
`evals/results/`. Each run uses a fresh copy of the database, so tests never create tickets
in the real one.

```bash
python -m evals.run_evals --mode mock          # free, uses the demo agent
python -m evals.run_evals --mode real          # real Claude (needs ANTHROPIC_API_KEY, uses credits)
python -m evals.run_evals --only policy        # one group
python -m evals.run_evals --cases evals/holdout.jsonl   # the held-out set
```

CI runs the eval set on the demo agent on every push and fails if the score drops below 90%.

### What the evals showed (demo agent)

| Run | Score |
|---|---|
| Demo agent v1 on the eval set | 35/60 (58%) |
| Demo agent v2 on the eval set, after fixing what failed | 60/60 (100%) |
| Demo agent v2 on 15 **held-out** questions it was never tuned on | 10/15 (67%) |
| Demo agent v2 after adding 16 new cases from manual testing | 62/76 (82%) |
| Demo agent v3, after fixing those | 75/76 (99%) |
| Demo agent v3 on the held-out questions | 9/15 (60%) |
| Demo agent v3 after 7 more cases from a second round of manual testing | 76/83 (92%) |
| Demo agent v4, after fixing those | 82/83 (99%) |
| Demo agent v4 on the held-out questions | 9/15 (60%) |
| Demo agent v4 after 3 more cases (general cancel question, returns before delivery) | 83/86 (97%) |
| Demo agent v5, after fixing those | 85/86 (99%) |
| Demo agent v5 on the held-out questions | 9/15 (60%) |
| Demo agent v6 with a new `list_products` tool, plus 4 cases ("what do you sell?", "change order") | 90 cases: 89/90 (99%) |
| Demo agent v6 on the held-out questions | 9/15 (60%) |

The first run showed the keyword agent failing on paraphrases ("send an item back" instead
of "return"), price questions, greetings and two-part questions. I fixed those and it reached
100%, but only on questions I had seen while fixing it. On new questions it dropped to 67%.
That is the main lesson: **a score on cases you tuned against is not proof**, so the
held-out set stays untouched. It also shows why a keyword matcher isn't enough and a real
model is needed.

The 16 new cases came from trying the bot by hand: it opened a ticket for "where is my
order?" instead of asking for the number, opened a ticket for an off-topic question, and
ignored "cancel". Each failure became a case, so it can't come back unnoticed. Fixing them
also showed two new problems:
- "Has my package shipped yet?" still fails: the words also match a shipping-policy
  question, and a keyword matcher can't tell the two apart.
- The held-out score went **down** (10 to 9): the new "decline off-topic questions" rule also
  declined a real complaint about a defective keyboard. A fix for one problem broke another,
  and only the held-out set caught it.

Manual testing also showed a gap in the tools themselves: nothing could list the
catalogue, so "what do you sell?" had no good answer for either agent. That became a fifth
tool, `list_products`.

The privacy cases also led to a fix in the tool itself: `lookup_order` no longer sends the
customer's name to the model, because the model doesn't need it, and data it never sees it
can't leak. The full results are in `evals/results/`.

> The real Claude agent's score isn't in the table yet, because running it costs API credits.
> Run `python -m evals.run_evals --mode real` with your own key to measure it.

---

## Project structure

```
.
├── app/
│   ├── database.py    # SQLite setup + seed data (orders, products, FAQs)
│   ├── tools.py       # the 5 tools (real SQL)
│   ├── mcp_server.py  # MCP server that publishes the 5 tools
│   ├── toolbox.py     # MCP client (default) or direct function calls
│   ├── agent.py       # the agentic loop (the real brain, uses Claude)
│   ├── mock_agent.py  # demo-mode stand-in so it runs with no API key
│   ├── server.py      # Flask API  (POST /chat, GET /health)
│   └── cli.py         # terminal chat client
├── evals/
│   ├── cases.jsonl    # 60 test cases
│   ├── holdout.jsonl  # 15 held-out cases
│   ├── run_evals.py   # runs and scores them
│   └── results/       # saved runs + latest.md
├── test_mcp.py        # MCP server tests (no key needed)
├── test_evals.py      # tests for the eval checks themselves
├── test_agent.py      # end-to-end test that calls the real API
├── requirements.txt
├── .env.example       # copy to .env and add your key
└── README.md
```

Files are split **by concern** on purpose — database in one file, tools in another, the
loop in another — so each piece can be tested and debugged on its own.

---

## How to run it

### 1. Install the dependencies
```bash
pip install -r requirements.txt
```

### 2. (Optional) Add a Claude API key
**You can skip this and it still runs** — see "Demo mode" below.
If you want the real Claude model, set your own key:
```bash
export ANTHROPIC_API_KEY="sk-ant-...your key..."
```
Or copy `.env.example` to `.env` and paste your key there.

### 3a. Run it in the terminal (easiest)
```bash
python -m app.cli
```
It prints whether it's in demo mode or using the real model, then you can type things like:
- `where is my order ORD1001?`
- `do you have earbuds in stock?`
- `what is your return policy?`
- `I got a damaged keyboard on order ORD1004, I want a refund`  ← this should escalate

### 3b. Or run it as a backend API
```bash
python -m app.server
```
Then in another terminal:
```bash
curl -X POST http://localhost:5000/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "where is order ORD1001?", "session_id": "abc"}'
```
The response includes both the reply **and** a `tools_used` list, so you can see exactly
what the agent did (useful for a dashboard or for debugging).

### 4. Run the test
```bash
python test_agent.py
```
This runs three realistic questions and prints which tools the agent chose for each.
(Needs a real key, since it tests the real Claude agent.)

---

## Demo mode vs real mode

- **No API key set → demo mode.** A small keyword-based stand-in agent (`app/mock_agent.py`)
  handles the conversation. It is *not* smart — it just matches keywords to pick a tool —
  but it calls the **exact same tools and the same database** as the real agent. So the
  agentic flow (pick a tool → run real SQL → answer from real data) is genuinely shown, and
  anyone can try the project instantly with no signup and no cost.
- **API key set → real mode.** The real Claude model (`app/agent.py`) takes over. Now the
  language understanding and tool decisions are actually intelligent, and the keyword
  guessing is gone entirely.

The switch happens automatically in `build_agent()`. The server and CLI don't know or care
which one they got, because both return the same shape.

> ⚠️ No API key is hardcoded into the project, and you shouldn't add one to the code either.
> Any real key pushed to a public repo gets scraped and charged to whoever owns it. Demo mode
> is the safe way to let people try it without a key.

---

## Design choices (and what I'd change for production)

I picked things that work now but noted where they'd grow:

- **SQLite** → easy, zero-setup, same SQL shape as MySQL. For production I'd move to
  **MySQL**. All DB access is in `database.py`, so swapping it is a one-file change.
- **In-memory session store** in `server.py` → fine for a demo, but it's lost on restart and
  won't work across multiple servers. In production I'd store sessions in **Redis** so the
  agent's memory survives and scales horizontally.
- **A turn limit (`MAX_TURNS`)** in the loop → stops a confused model from looping forever
  and burning credits. Small thing, but it's the kind of safety rail a real product needs.
- **Tool results returned to the API as JSON** → keeps the data structured so the model
  reads it reliably.

---

## Tech used

Python · Flask · SQLite · Anthropic Claude API (tool-calling) · MCP (Model Context Protocol) · an eval set with automatic scoring · pytest · Docker · GitHub Actions · a CLI and an HTTP API.
