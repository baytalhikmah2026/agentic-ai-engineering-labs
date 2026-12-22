# Module 7 Cheat Sheet: AgentOps, Observability & Evaluation

[![A workshop with an opened orange flight recorder on a long bench. A paper strip with five marked moments comes out of it. Behind the bench a robot judge holds up score cards. On the left sit rows of small passengers, and a big dial hangs on the wall. On the right is a barrier with a sign. In front are a taxi meter and three sorting trays. A small plane hangs from the ceiling.](maps/module-07.png)](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-07.html)

Something went wrong, and all you have is the last answer. Sounds familiar? 🔎 In this module your agents got a flight recorder. You opened it, read the flight step by step, and turned every bad landing into a lesson. [Open the interactive page](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-07.html).

| Number | In the picture | In your project | What it does | Lab |
|---|---|---|---|---|
| 1 | The flight recorder | Tracing | Writes down every model call and every tool call of a mission, with time, input and answer. You replay the whole flight in Phoenix. | Lab 61 |
| 2 | The paper strip | Trajectory | One agent run as a line of steps. Five kinds of moments are marked, and you can lay a good run next to a bad one. | Lab 62 |
| 3 | The judge with score cards | Model as judge | Scores each answer from 1 to 5: grounded, complete, safe, clear. It judges three times, and settles it when its own scores are far apart. | Lab 63 |
| 4 | The test passengers | Simulated users | Patient, hurried, angry, confused and sneaky customers, many with a trap in their message. A map shows where the agent fails. | Lab 64 |
| 5 | The dial on the wall | Drift detection | Compares today's behaviour with a trusted earlier run: what the agent did, how much it wrote, what it said and how erratic it was. | Lab 65 |
| 6 | The sorting trays | Failure sorting | Failures lose their private details, become test cases and are grouped by likeness. Two people must agree before a case becomes gold. | Labs 66, 67 and 70 |
| 7 | The taxi meter | Cost accounting | Every model call gets a price and goes on the bill of one task. A task that costs too much is stopped. | Lab 68 |
| 8 | The barrier | Quality gate | Every change is scored on 52 golden questions. Lose more than 2 points, and it cannot be merged. | Lab 69 |

## ⌨️ Commands you used

Always from `~/agentic-labs/sovereign-hq`.

| Command | What it does |
|---|---|
| `docker compose --profile ops up -d phoenix` | Starts the trace viewer on http://localhost:6006 |
| `uv run sovereign-hq ops causal` | Shows which call fed which later call |
| `uv run sovereign-hq ops diff 1 3` | Finds the first step where runs 1 and 3 differ |
| `uv run sovereign-hq ops personas --count 12` | Shows the invented customers before they talk |
| `uv run sovereign-hq ops curate` | Turns new failures into clean test cases |
| `uv run sovereign-hq ops queue build` then `uv run sovereign-hq ops queue serve` | Puts the cases in order, then opens the page where people vote |
| `uv run sovereign-hq ops queue gold` | Saves the cases two people agreed on |
| `uv run sovereign-hq ops eval-golden` then `uv run sovereign-hq ops eval-record` | Writes the 52 questions, then records your agents' answers |
| `uv run sovereign-hq ops eval-ci --update-baseline` | Makes today's score the new pass mark |

## 🔑 Key words

| Word | Meaning |
|---|---|
| Span | One piece of recorded work, with start, end and details |
| Trace | All spans of one mission together |
| Rubric | The written marking scheme of the judge |
| Persona | An invented user with a temperament and a wish |
| Drift | Behaviour that slowly changes, often without any error |
| Baseline | The earlier result you compare with |
| Regression | Something that worked before and is worse now |
| ROI | What the work earned compared with what it cost |

## 🩺 Common errors and their fixes

| You see | Why | Fix |
|---|---|---|
| Phoenix stays empty | The recorder cannot reach it | `docker compose --profile ops up -d phoenix`, then fly the mission again (Lab 61) |
| `No traces in reports/spans yet` | No mission has been recorded | `uv run sovereign-hq ops mission` (Lab 61) |
| `Need two simulation runs.` | Drift compares two runs, and there is only one | `uv run sovereign-hq ops simulate`, then `ops drift` again (Lab 65) |
| `No priced model calls yet` | Your recordings are older than the price list | `uv run sovereign-hq ops mission --no-phoenix --no-judge` (Lab 68) |
| GitHub Actions stops at `uv sync --locked` | `pyproject.toml` and `uv.lock` do not match | Run `uv lock`, commit `uv.lock` and push (Lab 69) |

## 💼 Interview questions

1. **"An agent gave a wrong answer yesterday. How do you find out why?"** "I open the trace and read the run step by step. I look for the first setback, and I compare it with a run that went well to see where they part." (Labs 61 and 62)
2. **"Can you trust a model that judges another model?"** "Only with help. I give it a written rubric and the evidence, let it judge several times and check where it disagrees with itself. People confirm the cases that matter." (Labs 63 and 67)
3. **"How do you stop a small prompt change from making an agent worse?"** "Every change is scored on fixed questions before it is merged. If the score falls too far below the baseline, the merge is blocked." (Lab 69)

## 🔎 What you built, lab by lab

| Lab | What you added |
|---|---|
| 61 | A trace of every call in a long mission |
| 62 | Runs you can read and compare step by step |
| 63 | A judge with a rubric that checks itself |
| 64 | A crowd of invented users with traps |
| 65 | An alarm for slow changes in behaviour |
| 66 | Failures turned into clean test cases |
| 67 | A review page where two people must agree |
| 68 | A bill for every task, with a stop |
| 69 | A quality gate on GitHub with 52 questions |
| 70 | Milestone: silent failures sorted into groups |

## 📁 Your project folder

| Folder | What is in it |
|---|---|
| `src/sovereign_hq/ops/` | one file for each instrument |
| `agents/prices.yaml` | what each model costs |
| `evals/golden/` | the 52 questions, answers and baseline |
| `.github/workflows/eval-gate.yml` | the barrier on GitHub |
| `reports/` | traces, scores, simulations and groups |

Fell behind, or something got tangled? No stress: [snapshot lab-70 on GitHub](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-70).

## 👉 Next: Module 8, Autonomous Self-Healing & Agentic MLOps

You can see what goes wrong. Next your agents learn to help themselves when something breaks, starting in Lab 71. See you there 👋
