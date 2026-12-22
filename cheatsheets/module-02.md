# Module 2 Cheat Sheet: Cognitive Memory Architectures & Shared State

[![A small library with its basement cut open. A robot librarian, the agent, stands behind a loan desk with a reader's folder and a screen with sticky notes. A card catalogue, a subject map, a wall of names joined by strings, a whiteboard with a bell and an open manuscript stand around it. Below the floor are the archive boxes.](maps/module-02.png)](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-02.html)

Remember the library's loan desk from Lab 11? 📚 A good librarian does not carry every book in their head: they know where to look. This is the memory you built, from the sticky note next to the screen to the boxes in the basement. [Open the interactive page](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-02.html).

| Number | In the picture | In your project | What it does | Lab |
|---|---|---|---|---|
| 1 | The loan desk | Threads | One folder per conversation, such as `thr-7c2e91d4`, and only its owner can open it. If it gets too thick, the oldest pages stay in the drawer. | Lab 11 |
| 2 | The sticky notes | Core memory | A few lasting facts about a user, in every prompt: 600 characters for who they are, 400 for what they prefer. The agent rewrites them itself. | Lab 12 |
| 3 | The card catalogue | Recall memory | Recent messages in Redis, found by their words in an instant. Facts stay 30 days, small talk one day. | Lab 13 |
| 4 | The basement boxes | Archive | Messages older than 7 days, moved into small Parquet files. DuckDB searches them there, a little slower but very cheap. | Lab 14 |
| 5 | The subject map | Knowledge search | Company documents in Chroma, placed by meaning. A second model re-reads the best ten, and if none is good enough the agent says so. | Labs 15 and 16 |
| 6 | The wall of strings | Knowledge graph | People, companies, shipments and carriers, joined by facts. "Our CTO", "Alice" and "Alice Smith" are one card. | Lab 17 |
| 7 | The abstract and the manuscript | Summaries | A summary where every fact points to its message, such as `(#3)`. The auditor compares them and rewrites a summary that drifts from the original. | Lab 18 |
| 8 | The staff whiteboard | Blackboard | Notes shared by all agents. Each one writes only in its own column, and a bell rings at every new note. | Lab 20 |

## ⌨️ Commands you used

Always from `~/agentic-labs/sovereign-hq`. Where you see a gap, such as `<question>`, fill it in yourself.

| Command | What it does |
|---|---|
| `docker compose up -d` | First: starts Ollama, Redis and Chroma |
| `uv run sovereign-hq chat "<question>" --user anna` | A new conversation. Add `--thread` and its ID to go on with an old one |
| `uv run sovereign-hq threads --user anna` | Lists Anna's conversations and their IDs |
| `uv run sovereign-hq memory sync --user anna` | Copies saved threads into Redis again, for example after Redis was off |
| `uv run sovereign-hq memory archive` | Moves messages older than 7 days out of Redis into the archive |
| `uv run sovereign-hq memory ingest` | Fills Chroma with the 21 pieces of the company documents |
| `uv run sovereign-hq memory graph-build` | Builds the knowledge graph from records and team notes |
| `uv run sovereign-hq memory summarize <thread> --user anna` then `uv run sovereign-hq memory audit <thread> --user anna` | Writes a summary, then checks it against the original messages |
| `uv run sovereign-hq board watch` | Shows every new note on the blackboard; Ctrl+C stops it |

## 🔑 Key words

| Word | Meaning |
|---|---|
| Context window | How much text the model can read at once. Every memory competes for this space |
| TTL (time to live) | How long Redis keeps a record before it removes it by itself |
| Embedding | A list of numbers for the meaning of a text; similar meaning, similar numbers |
| Chunk, metadata | A small piece of a document / its labels, such as source, section or customer |
| Reranker | A second model that reads the question and one passage together, and scores the fit |
| Entity resolution | Seeing that different names mean the same person or company |
| Contextual compression | Shortening a long tool result for the current question. Rules such as "never" always stay |
| Pub/Sub | One side publishes a message, everyone who is subscribed gets it at once |

## 🩺 Common errors and their fixes

| You see | Why | Fix |
|---|---|---|
| `ConnectionError` about `localhost:6379` or `:8000` | Redis (6379) or Chroma (8000) is not running | `docker compose up -d` (Labs 13 and 15) |
| `0 earlier message(s) loaded` on a follow-up | Without `--thread`, a new conversation starts | Copy the "Continue with" line, or look up the ID with `threads` (Lab 11) |
| Every question ends with `Nothing is relevant enough` | The knowledge store is empty, or a limit in `.env` is too high | Run `memory ingest`; keep 0.5 and 0.0 (Lab 16) |
| A filter for "nordwind pharma" finds nothing | Filters compare letter by letter, capitals included | Write `Nordwind Pharma` (Lab 15) |
| The agent says "noted", but `memory show` is empty | A small model may say it without calling the tool | Ask directly: "Save in your core memory that …" (Lab 12) |

## 💼 Interview questions

1. **"How do you give an assistant memory about its users?"** "In layers: a short profile that is always in the prompt, recent messages in a fast store, old ones in cheap files, and a search tool for each. Every query filters by user." (Labs 11 to 14)
2. **"Your RAG system answers questions the documents do not cover. What do you do?"** "I add a quality bar: a similarity limit, then a reranker. If nothing passes, the tool tells the model to say the documents do not cover it." (Lab 16)
3. **"How do two agents share work without overwriting each other?"** "Through a shared board. Each agent writes only in its own section, notes have versions, and an update based on an old version is refused." (Lab 20)

## 📚 What you built, lab by lab

| Lab | What you added |
|---|---|
| 11 | Threads that belong to one user, with the oldest messages left out when needed |
| 12 | Core memory the agent edits itself |
| 13 | Recall memory in Redis, with a lifetime that depends on the content |
| 14 | An archive of Parquet files, searched with DuckDB |
| 15 | Documents cut into pieces and stored by meaning in Chroma |
| 16 | A quality bar with a reranker, and an honest "not covered" |
| 17 | A knowledge graph of people, companies and shipments |
| 18 | Summaries with sources, and an auditor that checks them |
| 19 | Compression for long tool results, and a look at Ollama's prompt cache |
| 20 | Milestone: the blackboard where Dana and Omar plan together |

## 📁 Your project folder

| Folder | What is in it |
|---|---|
| `src/sovereign_hq/memory/` | one file for each memory |
| `data/state/hq.sqlite` | threads, core memory, summaries |
| `data/archive/` | the Parquet boxes |
| `data/seed/docs/` | the four company documents |
| `compose.yaml` | Ollama, Redis, Chroma; Pinecone is optional |

Fell behind, or something got tangled? No stress: [snapshot lab-20 on GitHub](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-20).

## 👉 Next: Module 3, The Model Context Protocol (MCP) – "USB-C for AI"

Your agents remember. Next, one standard plug gives them tools from any system: MCP, starting in Lab 21. See you there 👋
