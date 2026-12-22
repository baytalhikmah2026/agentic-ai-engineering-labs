# Module 6 Cheat Sheet: Agentic Commerce & The AP2 Protocol

[![A trade counter. In the middle a robot notary with glasses holds a stamp behind a desk. On the desk lie three papers, tied together with a gold chain. On the left stand a shop shelf and a key cabinet. On the right are a traffic light and a phone with a fingerprint. In front are a moon lamp with a company card, a glass ledger book and a sealed evidence envelope.](maps/module-06.png)](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-06.html)

Would you give your agent a company card? In this module you did, and you slept well. 🧾 Every purchase leaves three signed papers, stamped one to the next, and a notary who checks each stamp. [Open the interactive page](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-06.html).

| Number | In the picture | In your project | What it does | Lab |
|---|---|---|---|---|
| 1 | The purchase order | Intent mandate | Dana writes what the agent may buy, from whom and until when, and signs it. The agent works only from the signed text. | Lab 51 |
| 2 | The shop's stamped offer | Cart mandate | The merchant signs the exact items and total. The price holds for 15 minutes. One cent changed, and the stamp no longer fits. | Lab 52 |
| 3 | The gold chain | Mandate chain | The payment carries the fingerprints of the cart and the intent. A real paper from another deal does not fit into this chain. | Labs 53 and 54 |
| 4 | The company card | Night limits | The agent may buy while Dana sleeps, inside limits she signed: a time window, a maximum for each purchase, a budget and a number of purchases. | Lab 55 |
| 5 | The key cabinet | Published keys | The merchant publishes its public keys on its own website. The agent fetches them there, and accepts each signed cart only once. | Lab 56 |
| 6 | The glass ledger book | Test stablecoin | A private chain on your own computer with play money. The payment is written down for all to see, with the ID of the payment mandate. | Lab 57 |
| 7 | The sealed envelope | Evidence bundle | All papers and public keys in one file. An arbitrator can check them offline, as of the moment of payment, without trusting either side. | Lab 58 |
| 8 | The traffic light and the phone | Policy gate | Hard rules and a risk score decide: pay, ask Dana or stop, always with reasons. Dana says yes with her fingerprint, for exactly this payment. | Labs 59 and 60 |

## ⌨️ Commands you used

Always from `~/agentic-labs/sovereign-hq`. Where you see a gap, such as `<order>`, fill it in yourself.

| Command | What it does |
|---|---|
| `uv run sovereign-hq commerce intent "<order>" --merchant nordfreight --hours 24` | Dana signs what the agent may buy |
| `uv run sovereign-hq commerce cart` | The shop signs a fresh offer, valid for 15 minutes |
| `uv run sovereign-hq commerce chain` | Ties intent, cart and payment together and checks them |
| `uv run sovereign-hq commerce pay` | Reserves the money at the mock processor |
| `uv run sovereign-hq commerce step capture` | Takes the reserved money. Other steps: `void`, `refund` |
| `uv run sovereign-hq commerce hnp-intent` | Dana signs the limits for the night |
| `uv run sovereign-hq commerce jwks-serve` | Publishes the shop's keys. Keep this terminal open |
| `docker compose --profile chain up -d anvil` | Starts the private test chain |
| `uv run sovereign-hq commerce token-deploy` then `uv run sovereign-hq commerce token-pay` | Creates the play money, then pays the shop with it |
| `uv run sovereign-hq commerce passkey-register` then `uv run sovereign-hq commerce approve-payment` | Registers Dana's fingerprint once, then asks her to approve |

## 🔑 Key words

| Word | Meaning |
|---|---|
| AP2 | Agent Payments Protocol: open rules for agents that buy for people |
| Mandate | A signed record of what someone agreed to |
| JWS, JWT | Signed text in three parts. Everyone can read it, nobody can change it unnoticed |
| Authorise, capture | First reserve the money, later take it |
| `kid` | The name of the key that made a signature |
| `jti` | The serial number of a signature. Seen twice means someone used it again |
| Hard rule | Always stops the payment, whatever the score says |
| Passkey | A key that stays in your phone and answers to your fingerprint |

## 🩺 Common errors and their fixes

| You see | Why | Fix |
|---|---|---|
| `expired_token: The token is expired` | The offer is older than 15 minutes | `uv run sovereign-hq commerce cart`, then `commerce chain` or `commerce pay` again (Labs 52 to 54) |
| `REJECTED: replay: this cart signature was already used` | Every signed cart counts only once | `uv run sovereign-hq commerce cart` makes a new one (Lab 56) |
| `Could not fetch the key set` | The key server is not running | Start `uv run sovereign-hq commerce jwks-serve` in another terminal (Lab 56) |
| A connection error to `localhost:8545` | The test chain is not running | `docker compose --profile chain up -d anvil`, then deploy the token again (Lab 57) |
| `Not approved: no passkey registered yet` | The payment site does not know Dana's phone | `uv run sovereign-hq commerce passkey-register` (Lab 60) |

## 💼 Interview questions

1. **"An agent bought something. How do you prove that it was allowed to?"** "I keep three signed mandates: the user's instructions, the merchant's exact cart and the payment. The payment holds the fingerprints of the other two, so I can check the whole chain." (Lab 54)
2. **"How do you let an agent buy while nobody is watching?"** "The user signs limits in advance: a time window, a maximum for each purchase, a total budget and a number of purchases. Code checks them every time. Outside the limits, the agent asks." (Lab 55)
3. **"Why should a decision about a payment list its reasons?"** "So people can understand it, question it and correct the rules. A number alone does not tell the finance team what to do." (Lab 59)

## 🧾 What you built, lab by lab

| Lab | What you added |
|---|---|
| 51 | Signed instructions for a shopping agent |
| 52 | A shop that signs its exact offer |
| 53 | A payment that is reserved, taken and refunded |
| 54 | One chain through all three papers |
| 55 | An agent that buys at night, within limits |
| 56 | A shop key fetched from the web, each cart used once |
| 57 | A payment in play money on your own chain |
| 58 | An evidence file that can be checked offline |
| 59 | A policy gate that explains every decision |
| 60 | Milestone: a payment approved by fingerprint |

## 📁 Your project folder

| Folder | What is in it |
|---|---|
| `src/sovereign_hq/commerce/` | one file for each step of a purchase |
| `infra/commerce/payment_policy.yaml` | the rules the finance team can change |
| `infra/contracts/` | the play-money token |
| `data/state/commerce/` | keys, signed papers and ledgers, never in Git |

Fell behind, or something got tangled? No stress: [snapshot lab-60 on GitHub](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-60).

## 👉 Next: Module 7, AgentOps, Observability & Evaluation

Your agent can pay. Now you want to see everything it does, minute by minute. Lab 61 starts the recorder. See you there 👋
