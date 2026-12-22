# Module 4 Cheat Sheet: Multi-Agent Orchestration & Design Patterns

[![A restaurant kitchen. A robot head chef stands behind the pass. Two cooks work at stoves on the left and right. On the wall hang an order rail with three lanes, a briefing board with a clock and a pantry door with a key. In front are a cake with an order card, four tasting spoons with voting flags and a kitchen scale.](maps/module-04.png)](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-04.html)

Module 4 turned your two agents into a kitchen brigade. 👩‍🍳 Everything meets at the pass, the counter where the head chef hands out orders and looks at every plate. Around it are the other ways of working together that you built. [Open the interactive page](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-04.html).

| Number | In the picture | In your project | What it does | Lab |
|---|---|---|---|---|
| 1 | The head chef at the pass | Supervisor | Splits the request, gives each worker one task and checks every result. Weak work goes back with a reason, at most twice. | Lab 31 |
| 2 | Cooks without a boss | Peer network | Everyone bids for a task: the best skills win, busy cooks bid lower. They hand work straight to each other and share news until all know the same. | Lab 32 |
| 3 | The cake and its order card | Planner, builder, reviewer | One plans, one builds, one checks. The builder never sees the checklist, so it writes a good note and not one that only ticks boxes. | Lab 33 |
| 4 | The kitchen scale | Reflection | The writer looks over its own draft. Then plain code checks the facts and the price, and a second model judges the reason. Three tries, then it stops. | Lab 34 |
| 5 | The order rail | Dynamic routing | Three lanes by risk. Lookups go to the small model, choices to the main model, and anything that changes records needs a check and your approval. | Lab 36 |
| 6 | The tasting panel | Ensemble | Four different voters judge the same question. The winner needs more than half of the weight; if not, a person decides. | Lab 37 |
| 7 | The briefing board and the clock | Shared context | The common part of a prompt comes first, so Ollama can reuse its work. Parallel branches read the board again at every heartbeat, so nobody works with old news. | Labs 38 and 39 |
| 8 | The pantry key | Locks | Only the holder may change the record. The key expires by itself, only its owner can give it back, and everyone takes keys in the same order. | Lab 40 |

## ⌨️ Commands you used

Always from `~/agentic-labs/sovereign-hq`. Where you see a gap, such as `<task>`, fill it in yourself.

| Command | What it does |
|---|---|
| `docker compose up -d` then `docker exec shq-ollama ollama pull qwen3.5:2b` | First: starts the services, then loads the small second model (needed once) |
| `uv run sovereign-hq team plan "Find a carrier for SHP-1100 and check its customs papers."` | A plan that is rewritten after every step. This ID does not exist, so watch it change course |
| `uv run sovereign-hq team route "<task>" "<task>"` | Sends each task down its lane and shows what the small model saved |
| `uv run sovereign-hq approvals list` | Shows the bookings that wait for your yes or no |
| `uv run sovereign-hq team reflect SHP-1003 --no-judge` | Reflection without the second model |
| `uv run sovereign-hq team cache` | Measures how much prompt work Ollama can reuse |
| `uv run sovereign-hq team locks --no-lock` | Twelve agents without locks: watch bookings get lost (demo data only) |

## 🔑 Key words

| Word | Meaning |
|---|---|
| Orchestration | Making several agents work as one team |
| Handoff | Passing a task with just enough context to another agent |
| Blast radius | How much harm a wrong result could do |
| Interleaved planning | One action, one look at the result, then a new plan |
| Quorum | The share of support a decision needs before it counts |
| Heartbeat | The regular moment when every branch reads the shared findings again |
| Race condition | The result depends on who is faster. That is how updates get lost |
| Deadlock | Two agents wait for each other's lock, forever |

## 🩺 Common errors and their fixes

| You see | Why | Fix |
|---|---|---|
| `model "qwen3.5:2b" not found` | The small model is not on your computer yet | `docker exec shq-ollama ollama pull qwen3.5:2b` (Labs 34 and 36) |
| `Stopped after 4 rounds.` | The supervisor kept handing out work without finishing | Run it again, or make the request more exact (Lab 31) |
| `No peer bid for this task` | None of the skill words are in your task | Use words such as "carrier", "customs papers" or "where is" (Lab 32) |
| `Paused: waiting for human approval` | An agent wants to book, and only you may say yes | `approvals approve` or `approvals reject` with the ID from the message (Labs 31 and 36) |
| `LockTimeout` | Too many agents waited for the same key | Use fewer agents. Whoever gave up has booked nothing (Lab 40) |

## 💼 Interview questions

1. **"When would you use a supervisor, and when a network of peers?"** "A supervisor when I need control and a check on every result. A network when no single agent should hold everything up, as long as I log each handoff and limit how many are allowed." (Labs 31 and 32)
2. **"Why not let the model check its own answer?"** "It often misses the same mistake twice. I check facts and sums in plain code, and use a different model for what code cannot judge." (Lab 34)
3. **"Two agents change the same record. How do you protect it?"** "With a lock in Redis that expires, a random token so only the owner can release it, and a fixed order when I need more than one lock." (Lab 40)

## 👩‍🍳 What you built, lab by lab

| Lab | What you added |
|---|---|
| 31 | A supervisor that hands out work and sends weak results back |
| 32 | A network of peers that bid, hand over and share news |
| 33 | Planner, builder and reviewer with two inspection gates |
| 34 | Self-check plus an independent validator |
| 35 | A planner that changes course after every result |
| 36 | Three lanes by risk, with a security checkpoint |
| 37 | Four voters, counted ballots and a quorum |
| 38 | Prompts in an order that Ollama can reuse |
| 39 | Parallel branches that stay in step |
| 40 | Milestone: locks, so twelve agents lose no booking |

## 📁 Your project folder

| Folder | What is in it |
|---|---|
| `src/sovereign_hq/orchestration/` | one file for each way of working together |
| `src/sovereign_hq/agent/` | the agent core from Module 1 that they all use |
| `.env.example` | the names of the small model and the validator model |

Fell behind, or something got tangled? No stress: [snapshot lab-40 on GitHub](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-40).

## 👉 Next: Module 5, Confidential Computing & Hardware-Rooted Security

Your team works together. Next you make sure it works on private data without giving any away, starting in Lab 41. See you there 👋
