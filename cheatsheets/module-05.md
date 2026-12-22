# Module 5 Cheat Sheet: Confidential Computing & Hardware-Rooted Security

[![A steel strongbox with a round door. On its left a robot inspector sits behind a checking window. On top of the box is a mechanical counter. A second box marked GPU is joined to it by a chain. In front are a cave with two paths, a courier case with a padlock and a letter with blacked-out lines. On the far right stands a tower of five sealed blocks.](maps/module-05.png)](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-05.html)

How do you hand a secret to a machine you do not own? You ask for proof first. 🔐 In this module you built a strongbox for your agent, and a checking window where it has to show who it is before anything goes in. [Open the interactive page](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-05.html).

| Number | In the picture | In your project | What it does | Lab |
|---|---|---|---|---|
| 1 | The strongbox | Enclave | A place where code and data stay hidden, even from the computer's owner. What is sealed here opens only for the same code on the same chip. | Lab 41 |
| 2 | The checking window | Attestation | The chip signs a statement about the code. The inspector checks signature, chip, code and a one-time number. In Kubernetes, a pod starts only after this check. | Labs 42 and 43 |
| 3 | The box on the chain | Confidential GPU | Model and prompts live in GPU memory, so the GPU needs papers too. The CPU signs for exactly this GPU report, so nobody can swap one in. | Lab 44 |
| 4 | The locked courier case | Key broker | Keeps the owner's secrets. It releases one only after the check, only to the enclave named in the rule, and locked for that enclave alone. | Lab 45 |
| 5 | The cave with a magic door | Zero-knowledge proof | The agent proves that it knows its secret, without showing it. The proof belongs to one exact claim: change one digit and it fails. | Lab 46 |
| 6 | The counter that only goes up | Rollback protection | Every save gets the next number. Someone puts back an old file? It is genuine, but its number is too low, so it is refused. | Lab 47 |
| 7 | The blacked-out letter | Private prompts | Names, e-mails, phone numbers and bank details become placeholders such as `[CUSTOMER_1]`. The model writes the letter, and the real details go back in afterwards. | Lab 48 |
| 8 | The tower of sealed blocks | Measured boot | Every start-up step, from firmware to agent, is fingerprinted in order. An inspector can check all five without any network. | Lab 49 |

## ⌨️ Commands you used

Always from `~/agentic-labs/sovereign-hq`. Where you see a gap, such as `<request>`, fill it in yourself.

| Command | What it does |
|---|---|
| `uv run sovereign-hq trust enroll --gpu` | First: puts your chip, your GPU and today's code on the trusted list |
| `uv run sovereign-hq trust secret-put margin 0.18 --for pricing` | The owner stores a secret and says who may have it |
| `uv run sovereign-hq trust price 1100 12` | Works out a price inside the enclave: 1100 km, 12 pallets |
| `uv run sovereign-hq trust zk-prove 1100 12` | Publishes the price with a proof |
| `uv run sovereign-hq trust budget-init 500` then `uv run sovereign-hq trust discount 120` | Sets the discount budget to 500 EUR, then grants 120 |
| `uv run sovereign-hq trust ask-private "<request>"` | Writes an e-mail; the model sees only placeholders |
| `uv run python scripts/coco_deploy.py` then `uv run python scripts/coco_status.py` | Starts the pricing pod in kind, then shows if it passed the check |
| `uv run sovereign-hq trust boot-golden` | Records the approved fingerprint of every start-up step |
| `uv run sovereign-hq trust bench` | Measures how long each protection takes |

## 🔑 Key words

| Word | Meaning |
|---|---|
| TEE, enclave | A protected area of the processor. In these labs a simulator plays the chip, with real cryptography |
| Measurement | The SHA-256 fingerprint of the code. One character changed, new fingerprint |
| Quote | The signed statement of the chip about the code that runs |
| Nonce | A random number that is used only once |
| Sealing | Locking data with a key that only this code on this chip can make again |
| Allow-list | The fingerprints the owner has approved |
| Init container | Runs before the main container. If it fails, the main one never starts |
| p50, p99 | Half of the runs, or 99 of 100, were at least this fast. p99 shows the slow ones |

## 🩺 Common errors and their fixes

| You see | Why | Fix |
|---|---|---|
| `cannot unseal this data` | The code or the chip key is different from when it was sealed | `git restore src/sovereign_hq/trust/workload.py`, or fetch the margin again (Lab 41) |
| `REJECTED` with `platform: not a trusted chip` | Your chip is not enrolled, or its key file is new | `uv run sovereign-hq trust enroll` (Lab 42) |
| A pod shows `ErrImageNeverPull` | The cluster does not have the image, for example after you created it again | `kind load docker-image sovereign-hq/trust:dev --name sovereign-hq`, then deploy again (Lab 43) |
| `vault: no secret called 'margin'` | The owner has not stored it yet | `uv run sovereign-hq trust secret-put margin 0.18 --for pricing` (Lab 45) |
| `No usable margin` | The enclave has nothing to calculate with | `uv run sovereign-hq trust fetch margin` (Lab 46) |

## 💼 Interview questions

1. **"What does remote attestation prove?"** "That a certain piece of code runs on a chip I trust, right now. The chip signs the code's fingerprint together with my one-time number." (Lab 42)
2. **"The data is encrypted and signed. Why do you still need a counter?"** "Because an old copy is genuine too. Sealing tells me who wrote it, not when. A counter that only goes up shows me that it is out of date." (Lab 47)
3. **"How can you use an outside model with private customer data?"** "I replace the private details with placeholders before the text leaves, keep the table inside, and put the details back into the answer. I also log what went out." (Lab 48)

## 🔐 What you built, lab by lab

| Lab | What you added |
|---|---|
| 41 | An enclave simulator that measures code and seals data |
| 42 | A verifier that checks a signed quote |
| 43 | An agent pod that must pass the check before it starts |
| 44 | CPU and GPU checked as one pair |
| 45 | A key broker that hands out secrets by rule |
| 46 | A zero-knowledge proof in pure Python |
| 47 | A counter that catches old copies |
| 48 | A model that writes without seeing private details |
| 49 | Measured boot, checked without a network |
| 50 | Milestone: a stopwatch on everything you built |

## 📁 Your project folder

| Folder | What is in it |
|---|---|
| `src/sovereign_hq/trust/` | one file for each protection |
| `src/sovereign_hq/trust/workload.py` | the measured pricing code; every character counts |
| `infra/trust/golden.json` | the approved start-up fingerprints |
| `infra/k8s/coco/` | the pod with its check at the door |
| `data/state/trust/` | the simulated chip and your sealed files, never in Git |

Fell behind, or something got tangled? No stress: [snapshot lab-50 on GitHub](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-50).

## 👉 Next: Module 6, Agentic Commerce & The AP2 Protocol

Your agent can keep a secret. Next it learns to buy something without ever overspending, starting in Lab 51. See you there 👋
