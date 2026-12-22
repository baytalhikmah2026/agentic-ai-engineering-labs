# Module 1 Cheat Sheet: Foundations of Agentic Logic & Determinism

[![The cockpit of a small propeller plane, seen from inside. A robot pilot, the agent, sits between a checklist on a stand and a licence card. On the instrument panel are three warning lights, a fuel gauge for tokens and a radio to the tower. Outside the window is the engine with its propeller. A small closed flight recorder stands on the floor.](maps/module-01.png)](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-01.html)

Remember the written checklist from Lab 1? ✈️ No pilot takes off without one, and neither does your agent. This is its cockpit: every light, gauge and radio you see is something you built. [Open the interactive page](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-01.html).

| Number | In the picture | In your project | What it does | Lab |
|---|---|---|---|---|
| 1 | The checklist | Settings and check | Every setting starts with `SHQ_` and has a type. A typo stops the program before take-off, not in mid-air. | Lab 1 |
| 2 | The engine | Ollama | Runs the local model `qwen3.5:4b` in Docker. No engine, no flight, so start it first. | Lab 1 |
| 3 | The pilot | The agent | Thinks, asks for one action, reads the result, and goes again. It only asks: your code does the action. | Labs 2 and 3 |
| 4 | The pilot's licence | Personnel file | A YAML file with the role, the goal and the allowed tools. Your code checks the tool list, so nice words cannot talk their way past it. | Lab 4 |
| 5 | The warning lights | Guards | STEPS stops a run after 8 steps. LOOP catches the same action asked twice. RETRY tries a lost connection 3 times, then gives up. | Lab 7 |
| 6 | The fuel gauge | Token budget | 12,000 tokens per run. It is checked before and after every model call, and an empty tank ends the run. | Lab 9 |
| 7 | The radio to the tower | Approval gate | Booking spends money, so the run freezes in SQLite and waits for you. Minutes or days, it does not matter. | Lab 8 |
| 8 | The flight recorder | Trace | Writes down every step, with thoughts apart from actions, so you can replay the flight later. | Lab 10 |

## ⌨️ Commands you used

Always from `~/agentic-labs/sovereign-hq`. Where you see a gap, such as `<question>`, fill it in yourself.

| Command | What it does |
|---|---|
| `docker compose up -d` | First: starts Ollama |
| `uv run sovereign-hq check` | The checklist: settings, Ollama and models. You want "All systems go." |
| `uv run sovereign-hq ask "<question>"` | Asks Dana. Add `--profile customs_clerk` for Omar, `--budget 1000` for a smaller tank |
| `uv run sovereign-hq dispatch SHP-1004` | A whole mission; it stops for your approval before it books |
| `uv run sovereign-hq approvals list` then `uv run sovereign-hq approvals approve <approval>` | Who is waiting, then your yes. `--set carrier_id=CAR-04` changes it first; `reject` with `--reason` says no |
| `uv run sovereign-hq bookings` | What is really booked |
| `uv run sovereign-hq trace <run>` | Replays one run, step by step |
| `uv run sovereign-hq serve` | Starts the JSON-RPC server on port 8100; Ctrl+C stops it |
| `uv run python scripts/rpc_call.py ping` | A test call to that server, from a second terminal |
| `uv run pytest` | 13 tests with a pretend model, so Ollama can stay off |
| `git add -A` then `git commit -m "..."` then `git tag lab-NN` | Saves a checkpoint you can always return to |
| `git reset --hard lab-NN` then `git clean -fd` | The panic button: back to the end of Lab NN. Deletes all newer work, so run line 2 only if line 1 worked |

## 🔑 Key words

| Word | Meaning |
|---|---|
| ReAct loop | Thought, action, observation, and again, until there is a final answer |
| Structured output | The model must answer in a fixed JSON shape; Pydantic checks it, and one repair is allowed |
| Temperature, seed | How freely the model picks words / the starting number that makes a run easier to repeat. The `logic` preset uses 0.0 and 42 |
| JSON-RPC 2.0 | A small message format to call a method by name: `method`, `params`, `id`. MCP speaks it too |
| Exponential backoff | Waiting longer before each new try: 1 second, then 2 |
| Human in the loop | A person decides before a risky action happens |
| Token | A piece of text, about 4 characters; models count and charge in tokens |

## 🩺 Common errors and their fixes

| You see | Why | Fix |
|---|---|---|
| `NOT REACHABLE` next to Ollama | The engine is off: Docker or the Ollama container is not running | Start Docker, then `docker compose up -d` (Lab 1) |
| `Extra inputs are not permitted` | A setting name in `.env` has a typo | Compare the name with `.env.example` (Lab 1) |
| Runs stop after only a few steps, or tests fail for no clear reason | `SHQ_MAX_STEPS` is still set in this terminal from an experiment | Open a new terminal and try again (Labs 7 and 10) |
| `Budget stop before call 1` | The budget is smaller than the very first message | Give a larger `--budget`, or leave it out for 12,000 (Lab 9) |
| The agent says "booked", but nobody asked you | A model can claim things it never did | Trust `uv run sovereign-hq bookings`, not the sentence (Lab 8) |

## 💼 Interview questions

1. **"How do you stop an AI agent from running forever?"** "With limits in code, not in the prompt: a step limit, a check for repeated actions and a token budget that is tested before each call." (Labs 7 and 9)
2. **"How do you keep a human in control of risky actions?"** "I mark the tool as needing approval. The run is saved in a database and only continues after a person approves, changes or rejects it." (Lab 8)
3. **"How do you test an agent when the model's answers change?"** "I swap the model for a fake one with fixed answers. Then my tests check the loop, the permissions and the guards, quickly and every time the same." (Lab 10)

## ✈️ What you built, lab by lab

| Lab | What you added |
|---|---|
| 1 | uv, typed settings, Ollama in Docker and the `check` command |
| 2 | The ReAct loop with its first two tools |
| 3 | Every step in strict JSON, checked by Pydantic; the `brief` command |
| 4 | Personnel files for Dana and Omar, with their own tools |
| 5 | Sampling presets, and a script to see how repeatable answers are |
| 6 | A JSON-RPC server on port 8100 |
| 7 | Retries with a limit, a step guard and a loop guard |
| 8 | The approval desk: approve, change or reject a booking |
| 9 | A token budget that works like a kill switch |
| 10 | Milestone: the first solo mission, its trace and 13 tests |

## 📁 Your project folder

| Folder | What is in it |
|---|---|
| `agents/profiles/` | Dana and Omar, one YAML file each |
| `data/seed/` | shipments, carriers and customs rules |
| `src/sovereign_hq/` | agent, core, llm, protocol, and the command line |
| `reports/traces/` | one file per run |
| `scripts/, tests/` | small helpers / the 13 tests |

Fell behind, or something got tangled? No stress: [snapshot lab-10 on GitHub](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-10).

## 👉 Next: Module 2, Cognitive Memory Architectures & Shared State

Your pilot forgets everything after landing. Next it gets a memory, starting in Lab 11 with threads that keep each conversation apart. See you up there 👋
