# Module 9 Cheat Sheet: Agent2Agent (A2A) & Federated Swarms

[![A sunny square with four small embassy houses, each with a flag. The first has a large business card at the door. The second is a registry with stars on its board. The third has a honeycomb front. The fourth has a glass vault. In the middle stands a table with a contract and two pens, next to it a stand with a photo of a damaged pallet. On the left a guard waits at a gate. A small truck drives along the front from Rotterdam past Istanbul to Dubai.](maps/module-09.png)](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-09.html)

Until now your agents only knew their own office. 🌍 In this module they stepped outside, met agents from other companies, and learned when to shake hands and when to keep the door closed. [Open the interactive page](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-09.html).

| Number | In the picture | In your project | What it does | Lab |
|---|---|---|---|---|
| 1 | The business card | Agent card | Says who runs an agent, what it can do and where to reach it. It is signed, so nobody else can hand out a copy with your name. | Lab 81 |
| 2 | The address book with stars | Registry and trust | Lists only agents with a genuine card and asks other registries when it does not know. Reviews need a real contract. A broken promise weighs three times. | Labs 84 and 87 |
| 3 | The table with two pens | Offer and contract | You ask (PROBE), the carrier offers (BID), and both sign the same text. Change one cent later, and everybody can see it. | Labs 82 and 83 |
| 4 | The truck on the road | Trip across borders | Several carriers share one trip, with customs time in between. Every part is booked, or none. | Lab 85 |
| 5 | The photo stand | Claims with a photo | The talk starts in words, asks for a photo and goes on without losing anything. The answer comes in the form the reader can use. | Lab 86 |
| 6 | The glass vault | Proof of work done | The partner runs your check in its enclave. The result is sealed with the code, the data and the contract. You pay when the seal holds. | Lab 88 |
| 7 | The honeycomb house | BeeAI partner | Another company with another framework. Its agent must follow rules: plan the route, find carriers, check customs, then answer. | Lab 89 |
| 8 | The guard at the gate | Secure connection | Both sides show a certificate. A token that lives ten minutes says what the visitor may do, one permission for each kind of request. | Lab 90 |

## ⌨️ Commands you used

Your contracts are in `data/state/federation/contracts`.

| Command | What it does |
|---|---|
| `docker compose --profile partners up -d --build` | Starts three partner companies in containers |
| `uv run sovereign-hq fed registries` | Starts the EU and Gulf registries. Keep this terminal open |
| `uv run sovereign-hq fed list http://localhost:8310/gcc http://localhost:8301` | Puts Gulf Reefer on the Gulf list, after checking its card |
| `uv run sovereign-hq fed deals` | Shows your offers: offered, accepted or expired |
| `uv run sovereign-hq fed accept <bid-id>` | Turns an open offer into a signed contract |
| `uv run sovereign-hq fed contract <your-contract.json>` | Checks a saved contract, even when the partner is offline |
| `uv run sovereign-hq fed idp` | Starts the service that hands out tokens. Keep it open |
| `uv run sovereign-hq fed partner gulf-reefer --secure --port 8443 --public-url https://localhost:8443` | Starts a partner that wants a certificate and a token |
| `uv run sovereign-hq fed pki rotate` | Renews certificates with a week or less left |

## 🔑 Key words

| Word | Meaning |
|---|---|
| A2A | An open protocol for agents of different companies |
| JWK Set | A public list of keys, so others can check your signature |
| TTL | How long an offer is good for |
| SLA | The promises behind a price, such as arriving on time |
| Fingerprint | A short code of the text. One change, and it is different |
| Hop limit | How often a question may be passed on |
| mTLS | Both sides of a connection show a certificate |
| Scope | One permission inside a token |

## 🩺 Common errors and their fixes

| You see | Why | Fix |
|---|---|---|
| `no agent card: ...` | The partner is not running, or is still starting | Start the partner first, then ask again (Labs 81 to 85) |
| `it is expired` | The offer was open for 15 minutes only | Send a new PROBE and accept the new BID straight away (Lab 83) |
| `port is already allocated` | A partner from an earlier lab still runs in a terminal | Stop it with `Ctrl+C`, then `docker compose --profile partners up -d` (Lab 85) |
| `no booked contract with this fingerprint` | The partner was restarted and forgot its bookings | Book a new job and prove that one (Lab 88) |
| `CERTIFICATE_VERIFY_FAILED` | One side still uses an older certificate | Stop the token service and the partner, then start both again (Lab 90) |

## 💼 Interview questions

1. **"What is the difference between MCP and A2A?"** "MCP connects an agent to tools. A2A connects an agent to other agents, also in other companies, with a card that says who they are and what they can do." (Lab 81)
2. **"How do two agents agree on a contract nobody can change later?"** "Both write the terms in one fixed form, take a fingerprint of it and sign that. If anyone changes a word, the fingerprint no longer fits." (Lab 83)
3. **"The other agent has a valid certificate. Is that enough?"** "It tells me who is calling, not what they may do. For that I check a short-lived token, with one permission for each kind of request." (Lab 90)

## 🌍 What you built, lab by lab

| Lab | What you added |
|---|---|
| 81 | A signed card other agents can find |
| 82 | Structured questions and signed offers |
| 83 | Contracts with two signatures |
| 84 | Registries that ask each other |
| 85 | A trip with several carriers and customs |
| 86 | A claim with words, a photo and a voice note |
| 87 | Reviews that need a real contract |
| 88 | Payment only for proven work |
| 89 | A partner built with another framework |
| 90 | Milestone: certificates, tokens and permissions |

## 📁 Your project folder

| Folder | What is in it |
|---|---|
| `src/sovereign_hq/federation/` | everything your agents do abroad |
| `agents/partners/` | the profiles of the three carriers |
| `partners/beeai-dispatcher/` | the BeeAI partner, a project of its own |
| `infra/federation/Dockerfile` | the image the partners run in |
| `data/state/federation/` | contracts, reviews, keys and certificates |

Fell behind, or something got tangled? No stress: [snapshot lab-90 on GitHub](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-90).

## 👉 Next: Module 10, Sovereign Autonomous Workforces & PhD Capstone

Your agents can deal with the world. In the last module they learn the rules of the countries they work in, starting in Lab 91. See you there 👋
