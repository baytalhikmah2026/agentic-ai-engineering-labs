# Module 8 Cheat Sheet: Autonomous Self-Healing & Agentic MLOps

[![A bright hospital hall. A robot nurse sits at a triage desk in the middle. Behind it are five doors with signs: wait, new map, answer again, repair and a person. On the left are a fuse box, a light board with a chart and a medicine cabinet. In front stand a rack with two patient charts and a running belt with a stopwatch. On the right is a small glass treatment room, and a young robot helper holds up a sheet marked draft.](maps/module-08.png)](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-08.html)

Things break. That part never changes. 🩹 In this module your agents learned what to do next: look first, treat the right thing, and call a person when it matters. [Open the interactive page](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-08.html).

| Number | In the picture | In your project | What it does | Lab |
|---|---|---|---|---|
| 1 | The triage nurse | Failure sorting | Looks at every failure and sends it to the right door. Clear cases are decided by rules, unclear ones by the model. Failed GitHub runs are sorted the same way. | Labs 71 and 77 |
| 2 | The glass treatment room | Try, heal, retry | A crashed job gets a patch written by a model. The patch is tried in a closed Docker box with no network, on a clean copy of the data. | Lab 72 |
| 3 | The fuse box | Circuit breaker | Half the calls fail? Then it stops calling and gives the last known price, marked as stale. After a pause, one trial call decides. | Lab 73 |
| 4 | The medicine cabinet | Data care | Messy files are cleaned, and rows nobody can trust wait in quarantine. Missing days are filled, and what is too old is thrown out. | Labs 74 and 76 |
| 5 | The light board | Root cause | The step that fails is only where it hurts. The board looks at earlier steps, finds the one that was slow or broken, and writes the report. | Lab 75 |
| 6 | The patient charts | Rollback | Every change is a numbered release. If a new one does badly, the last good one is back in one step, and new changes are frozen. | Lab 78 |
| 7 | The young helper | Pull request bot | Reads a bug report, writes a fix and a test, and checks both in a separate copy of the project. A person decides about merging. | Lab 79 |
| 8 | The running belt | Self-optimizing | Finds the slowest function and races it against a faster version. The new one stays only if the answer is the same and it pays for itself. | Lab 80 |

## ⌨️ Commands you used

Always from `~/agentic-labs/sovereign-hq`.

| Command | What it does |
|---|---|
| `uv run sovereign-hq heal classify --no-model` | Sorts with rules only. Unclear cases go to a person |
| `uv run sovereign-hq heal breaker --outage-start 8 --outage-end 12` | Replays a short outage. The breaker stays closed |
| `uv run sovereign-hq heal ingest data/seed/inbox/partner_rates.txt` | Cleans a messy rate sheet and shows the quarantine |
| `uv run sovereign-hq heal features --later 7` | Pretends a week has passed. Deletes rows that are too old |
| `uv run sovereign-hq heal ci --offline` | Sorts four practice logs. Nothing is run again yet |
| `uv run sovereign-hq heal registry deploy` then `uv run sovereign-hq heal registry watch --simulate good` | Makes a new release, then marks it as good |
| `uv run sovereign-hq heal registry unfreeze` | Allows new releases again, after you have looked |
| `uv run sovereign-hq heal evolve --calls-per-day 1` | Asks if a faster version is worth it for a rare job |

## 🔑 Key words

| Word | Meaning |
|---|---|
| Traceback | Python's report of a crash. The error is at the bottom |
| Schema drift | The data you receive changes its shape without warning |
| Sandbox | A closed space where code cannot reach anything important |
| Half-open | The breaker lets one call through to see if all is well |
| Quarantine | A shelf for rows that need a human look |
| Backfill | Computing the days that are missing |
| Post-mortem | A short write-up: what happened, why, and what now |
| Atomic | It happens completely or not at all |

## 🩺 Common errors and their fixes

| You see | Why | Fix |
|---|---|---|
| `TimeoutError: no result after 30.0 s` | Docker was still downloading the image | `docker pull python:3.13.18-slim-trixie`, then try again (Lab 72) |
| `Still failing` after two patches | A small model does not always get it in two tries | Run it again, or allow one more try with `--max-heals 3` (Lab 72) |
| `Could not set lock on file` | Another program has the feature store open | Close it, then run the command again (Lab 76) |
| `Not enough traffic to judge yet` | The release has fewer than 10 calls | `uv run sovereign-hq ops mission --no-phoenix`, or add `--simulate good` (Lab 78) |
| `403 Resource not accessible by personal access token` | Your GitHub token may read, but not do this | **Actions** (Lab 77) or **Pull requests** (Lab 79): **Read and write** (Labs 77 and 79) |

## 💼 Interview questions

1. **"An outside service keeps failing. Why not simply retry?"** "Because many agents retrying at once make it worse. I use a circuit breaker: it stops the calls, gives an honest fallback, and lets one trial call through after a pause." (Lab 73)
2. **"Would you let an agent fix code on its own?"** "I let it propose. The patch runs in a sandbox, the pull request brings a test and passes the checks, and a person reviews it before it is merged." (Labs 72 and 79)
3. **"A new release is slow and full of errors. What happens?"** "The health check notices, the last good release becomes active again in one step, and new releases are frozen until somebody has looked at the reason." (Lab 78)

## 🩺 What you built, lab by lab

| Lab | What you added |
|---|---|
| 71 | A triage desk for every kind of failure |
| 72 | A job that is patched in a locked box |
| 73 | A breaker with an honest fallback |
| 74 | A pipeline that cleans messy files |
| 75 | A detective that writes the report |
| 76 | A steward for the feature store |
| 77 | A CI agent that re-runs once, not forever |
| 78 | Releases with rollback and a freeze |
| 79 | A bot that opens draft pull requests |
| 80 | Milestone: code that gets faster and pays off |

## 📁 Your project folder

| Folder | What is in it |
|---|---|
| `src/sovereign_hq/healing/` | one file for each kind of help |
| `agents/contracts/` | the shape a carrier quote should have |
| `data/seed/inbox/` | two messy partner files |
| `data/state/registry.json` | your releases, and which one is active |
| `reports/postmortems/` | the reports of the detective |

Fell behind, or something got tangled? No stress: [snapshot lab-80 on GitHub](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-80).

## 👉 Next: Module 9, Agent2Agent (A2A) & Federated Swarms

Your agents can look after themselves. Next they meet agents from other companies, starting in Lab 81. See you there 👋
