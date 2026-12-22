# Module 10 Cheat Sheet: Sovereign Autonomous Workforces & PhD Capstone

[![A border crossing. A long wall with one gate divides the ground. On the left, at home, stand a sealed library with a big lock, a machine with two letter slots, a map with a marked territory and a control tower. In front are a desk with a logbook and a red button, and a passport booth with a robot officer. A white cooled truck waits on the road. Behind the gate rises the skyline of Dubai.](maps/module-10.png)](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-10.html)

The last module! 🏁 Your agents learned where the borders are: what may leave, what stays home, and who is allowed to say yes. Then the whole headquarters flew one mission from start to finish. [Open the interactive page](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-10.html).

| Number | In the picture | In your project | What it does | Lab |
|---|---|---|---|---|
| 1 | The wall with one gate | Data fortress | Traffic leaves only for addresses on a list. The code checks it, Docker and Kubernetes seal it, and a kill switch stops everything. | Lab 91 |
| 2 | The map with the territory | Data residency | Personal data stays in the EU, and each region keeps its own keys. The speed of light shows when a partner cannot be where it says. | Lab 92 |
| 3 | The passport booth | Agent identity | Your agent proves for whom it acts and how much it may spend, and shows nothing else. A signed company page proves that Caravan is Caravan. | Labs 93 and 95 |
| 4 | The sealed library | Private model | A model server with no way to the internet. Every model has a fingerprint, so a swapped one is noticed. | Lab 94 |
| 5 | The two letter slots | Hybrid models | Public questions may go to a big cloud model. Names are replaced first. Business secrets stay on your own machine. | Lab 96 |
| 6 | The cooled truck | Physical AI | The agent asks for cooling, but the truck has the last word. The agent practised in a digital twin and had to pass an exam first. | Labs 97 and 98 |
| 7 | The logbook and the red button | Board guardrails | Hard limits, checked by plain logic. Every finding goes into a signed log, and a crossed red line stops all traffic. | Lab 99 |
| 8 | The control tower | Full mission | Runs all seven stages of a mission. If a part fails, the tower takes it out and switches to plan B. | Lab 100 |

## ⌨️ Commands you used

Always from `~/agentic-labs/sovereign-hq`. Where you see a gap, such as `<your name>`, fill it in yourself.

| Command | What it does |
|---|---|
| `uv run sovereign-hq sov egress audit` | Tries to get out. On a normal laptop it does, and all traffic stops |
| `uv run sovereign-hq sov egress release` | Lets traffic flow again after you have looked |
| `docker compose --profile sovereign run --rm sealed-probe` | Shows that a sealed container reaches the model, not the internet |
| `uv run sovereign-hq sov id issue` | Gives your agent its credential |
| `uv run sovereign-hq sov model pin` | Saves the fingerprints of your models |
| `docker compose --profile iot up -d mosquitto` | Starts the message broker for the truck |
| `uv run sovereign-hq sov iot agent` | Starts the cooling agent. Use a first terminal |
| `uv run sovereign-hq sov iot truck --fault-at 40` | Starts the truck in a second terminal. It fails at minute 40 |
| `uv run sovereign-hq sov twin train` | Trains the cooling policy in the digital twin |
| `uv run sovereign-hq sov guard lift --by "<your name>"` | Ends a full stop. Your name goes into the log |

## 🔑 Key words

| Word | Meaning |
|---|---|
| Egress | Traffic that leaves your system |
| Residency | The rule that some data stays in one territory |
| Mandate | What a person allows an agent to do, with limits |
| SD-JWT | A signed credential you can show piece by piece |
| Air gap | No network connection to the outside |
| Interlock | A safety rule in the machine that beats any command |
| Digital twin | A simulation that behaves like the real machine |
| FDIR | Find the fault, take the part out, carry on with plan B |

## 🩺 Common errors and their fixes

| You see | Why | Fix |
|---|---|---|
| `the egress kill switch is on` | The audit of Lab 91 found a way out, as it should | `uv run sovereign-hq sov egress release` (Lab 91) |
| `No credential yet` | The credential is made by a command, not by Git | `uv run sovereign-hq sov id issue` (Lab 93) |
| `No trusted charter` | HQ is not running, so its public key cannot be read | `uv run sovereign-hq fed serve` in another terminal (Lab 95) |
| `Policy refused` | The policy was trained again and has no new signature | `uv run sovereign-hq sov twin gate` (Labs 98 and 100) |
| All `fed` and `hybrid` commands stop after the audit | A red line was crossed, and the order is still in force | `uv run sovereign-hq sov guard lift --by "<your name>"` (Lab 99) |

## 💼 Interview questions

1. **"How would you use a cloud model with customer data?"** "I classify every request with fixed rules first. Names and numbers are replaced before it leaves, and business secrets go to a model on our own machine." (Lab 96)
2. **"An AI controls a machine. How do you keep it safe?"** "The AI only asks. A small controller on the machine checks every reading and can say no. After a trip it stays off until a person has looked." (Lab 97)
3. **"What did you build in this course?"** "A headquarters for AI agents. They plan, use tools, work in teams, trade with other companies and recover from faults, inside limits that people set." (Lab 100)

## 🛂 What you built, lab by lab

| Lab | What you added |
|---|---|
| 91 | A wall around your data, with one gate |
| 92 | Rules for where data and keys may live |
| 93 | A passport for your agent |
| 94 | A model server without internet |
| 95 | A company identity machines can check |
| 96 | A router between cloud and home |
| 97 | A truck that listens to an agent, mostly |
| 98 | A policy trained in a digital twin |
| 99 | Hard limits and a log nobody can rewrite |
| 100 | Capstone: the whole headquarters on one mission |

## 📁 Your project folder

| Folder | What is in it |
|---|---|
| `src/sovereign_hq/sovereign/` | one file for each border |
| `src/sovereign_hq/hq/` | the mission of Lab 100 |
| `agents/egress.yaml` | the addresses traffic may go to |
| `agents/residency.yaml` | the regions and the territory |
| `agents/compliance.yaml` | the limits and red lines of the board |

Fell behind, or something got tangled? No stress: [snapshot lab-100 on GitHub](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-100).

## 🏁 Finish line

One hundred labs! You started with an empty folder, and now you have a headquarters of your own. Keep these ten sheets close, and show somebody what you built. Well done, and all the best on your way 👏
