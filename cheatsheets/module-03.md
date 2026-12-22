# Module 3 Cheat Sheet: The Model Context Protocol (MCP) – "USB-C for AI"

[![A tidy desk with a large USB-C hub in the middle. Cables run from it to three screens, a glass case with records, a calculator, a box of recipe cards, a small terminal with a yes and a no button, a router with a padlock and a small server rack with three containers.](maps/module-03.png)](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-03.html)

One plug for everything on the desk: that was the promise of USB-C, and it is the promise of MCP. 🔌 This is your desk at the end of Module 3. Every device was built once, and every AI app can use it. [Open the interactive page](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-03.html).

| Number | In the picture | In your project | What it does | Lab |
|---|---|---|---|---|
| 1 | The three screens | Hosts | The apps a person uses: MCP Inspector, VS Code, Claude Desktop. Each one starts or finds your server and shows what it offers. | Lab 21 |
| 2 | The hub | Aggregator | One client, many servers, all started at the same time. When two servers use the same tool name, both get a longer one, such as `carriers__lookup`. | Lab 27 |
| 3 | The glass case | Resources | Data to read, each piece with its own address, such as `records://bookings/SHP-1003`. The database is opened read-only, so looking never changes anything. | Lab 22 |
| 4 | The calculator | Tools | Actions with typed inputs. Your Python type hints become the form the AI sees, and a wrong value is refused before your code runs. | Lab 23 |
| 5 | The recipe cards | Prompts | Ready-made instructions a person picks. The server fills in the facts, always in the same order: ROLE, RULES, FACTS, TASK, OUTPUT FORMAT. | Lab 24 |
| 6 | The router with a lock | HTTP transport | stdio is a private cable on one computer. Streamable HTTP gives a server a network address, so every request must show a secret token. | Lab 26 |
| 7 | The yes and no buttons | Questions back | A server may ask too. **Elicitation** asks you, for example before a booking. **Sampling** asks your AI model, within the limits you set. | Labs 28 and 29 |
| 8 | The small server rack | Kubernetes server | Reading pods is free. Scaling and restarting need your yes and a reason, only for your own deployments, and never above 5 copies. | Lab 30 |

## ⌨️ Commands you used

Always from `~/agentic-labs/sovereign-hq`.

| Command | What it does |
|---|---|
| `uv run sovereign-hq mcp servers` | Lists all your MCP servers |
| `npx -y @modelcontextprotocol/inspector@2.16.0 uv run sovereign-hq mcp serve dispatch` | Opens one server in the Inspector; Ctrl+C stops it |
| `uv run sovereign-hq mcp prompt dispatch carrier_plan --arg shipment_id=SHP-1003 --run` | Fills in a prompt and runs it on your local model |
| `uv run sovereign-hq mcp handshake dispatch --mode auto` | Shows the agreed version, who the server is and what it can do |
| `uv run sovereign-hq mcp serve dispatch --transport http` | Gives the server a network address; leave this terminal open |
| `uv run sovereign-hq mcp remote http://127.0.0.1:8765/mcp` | Second terminal: connects to it with your token |
| `uv run sovereign-hq mcp call customs__lookup --arg country_code=SA` | Calls one tool through the hub |
| `kind create cluster --config infra/kind/cluster.yaml` then `uv run python scripts/k8s_apply.py` | Starts the small Kubernetes cluster, then puts the tracker in it |
| `kind delete cluster --name sovereign-hq` | **Deletes** the cluster and frees the memory; the two commands above bring it back |

## 🔑 Key words

| Word | Meaning |
|---|---|
| Host, client, server | The app you use / the part of it that holds one connection / your program with the tools |
| Transport | How messages travel: stdio on one computer, Streamable HTTP over the network |
| Handshake | The first messages of a connection: version, names, abilities |
| JSON Schema | The description of valid input. The AI reads it, the SDK enforces it |
| Bearer token | A long secret in the request. Whoever holds it gets in, so keep it in `.env` |
| Name collision | Two servers with a tool of the same name |
| Allow-list | A list of what is allowed; everything else is refused |
| Pod, deployment, replicas | One running copy / the order "keep N copies running" / that number N |

## 🩺 Common errors and their fixes

| You see | Why | Fix |
|---|---|---|
| The Inspector complains about a message it cannot read | A `print` in a stdio server lands in the middle of the conversation | Print to `sys.stderr` instead (Lab 21) |
| Claude Desktop does not show the server | A small JSON mistake, or the app was closed but not quit | Fix the red lines in the file, quit the app completely, start it again (Lab 21) |
| `Could not connect` over HTTP | The server is not running, the address misses `/mcp`, or it still has the old token | Check the address, then restart the server (Lab 26) |
| `No tool called lookup` | Several servers have a `lookup`, so all of them were renamed | Use the full name, such as `carriers__lookup` (Lab 27) |
| `The cluster is not reachable` | The cluster or Docker is not running | `kind get clusters`, then start Docker or create the cluster again (Lab 30) |

## 💼 Interview questions

1. **"What problem does MCP solve?"** "Without it, every AI app needs its own connection to every system. With MCP I write one server, and any host that speaks the protocol can use its tools, resources and prompts." (Lab 21)
2. **"When is something a tool, and when a resource?"** "If it already exists and reading it changes nothing, it is a resource. If it needs inputs and works something out or changes something, it is a tool." (Lab 23)
3. **"How would you let an AI manage a cluster safely?"** "Reading is open. Changes go through three layers: strict input rules, a list of allowed deployments, and a person who confirms with a reason." (Lab 30)

## 🔌 What you built, lab by lab

| Lab | What you added |
|---|---|
| 21 | Your first MCP server, used by three different apps |
| 22 | Read-only records with their own addresses |
| 23 | The quote tool, with every input checked |
| 24 | Three prompt templates that fill in the facts |
| 25 | The handshake, by hand and by command |
| 26 | The dispatch server on the network, behind a token |
| 27 | One client for eleven servers |
| 28 | A booking tool that asks you before it books |
| 29 | A server that borrows your model, within limits |
| 30 | Milestone: an MCP server that looks after a Kubernetes cluster |

## 📁 Your project folder

| Folder | What is in it |
|---|---|
| `src/sovereign_hq/mcp_servers/` | all servers, the hub, HTTP and your own host |
| `.vscode/mcp.json` | tells VS Code which servers to start |
| `scripts/mcp_handshake.py` | the handshake, message by message |
| `infra/kind/cluster.yaml` | the one-node cluster |
| `infra/k8s/` | what runs in it |

Fell behind, or something got tangled? No stress: [snapshot lab-30 on GitHub](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-30).

## 👉 Next: Module 4, Multi-Agent Orchestration & Design Patterns

One plug fits all your tools. Next, one agent stops doing everything alone: you build a team and someone to lead it, starting in Lab 31. See you there 👋
