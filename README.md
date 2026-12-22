# 👋 Welcome to the AI Agents Course: 100 Labs from MCP to Multi-Agent Labs!

This is the companion code for the Udemy course **[AI Agents Course: 100 Labs from MCP to Multi-Agent](https://www.udemy.com/course/agentic-ai-engineering/)** by Bayt Al Hikmah. Over 100 hands-on labs you'll build Sovereign HQ, the AI-agent headquarters of a cross-border logistics company, one small step at a time. 🛠️

Every lab has its own snapshot, so if you ever get stuck or just want to peek ahead, the finished code for that lab is one click away. 🙂

## 🧰 What you'll use

Python 3.13 with uv · Pydantic · Typer · FastAPI · Ollama (local models, no paid keys) · Docker Compose · Redis · Chroma · DuckDB · Model Context Protocol · A2A · Kubernetes (kind) · pytest

## 🚀 How to use the snapshots

- **Just want to look?** Click any lab below. It opens the code as it is at the end of that lab.
- **Want to start a lab from the previous one?** Clone the repository and jump to that lab's snapshot (the tags run from `lab-01` to `lab-100`). For example, to start Lab 13 from the end of Lab 12:

```bash
git clone https://github.com/baytalhikmah2026/agentic-ai-engineering-labs.git
cd agentic-ai-engineering-labs
git checkout lab-12
```

## 📄 Cheat sheets, one per module

One picture you can walk around in 3D, with every command, the key words, common errors and interview questions. Open the interactive page, or print the PDF and pin it above your desk. 📌

| Module | Interactive page | PDF |
|---|---|---|
| Module 1: Foundations of Agentic Logic & Determinism | [Open](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-01.html) | [PDF](cheatsheets/1%20Module%2001%20Cheat%20Sheet.pdf) |
| Module 2: Cognitive Memory Architectures & Shared State | [Open](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-02.html) | [PDF](cheatsheets/1%20Module%2002%20Cheat%20Sheet.pdf) |
| Module 3: The Model Context Protocol (MCP) – "USB-C for AI" | [Open](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-03.html) | [PDF](cheatsheets/1%20Module%2003%20Cheat%20Sheet.pdf) |
| Module 4: Multi-Agent Orchestration & Design Patterns | [Open](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-04.html) | [PDF](cheatsheets/1%20Module%2004%20Cheat%20Sheet.pdf) |
| Module 5: Confidential Computing & Hardware-Rooted Security | [Open](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-05.html) | [PDF](cheatsheets/1%20Module%2005%20Cheat%20Sheet.pdf) |
| Module 6: Agentic Commerce & The AP2 Protocol | [Open](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-06.html) | [PDF](cheatsheets/1%20Module%2006%20Cheat%20Sheet.pdf) |
| Module 7: AgentOps, Observability & Evaluation | [Open](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-07.html) | [PDF](cheatsheets/1%20Module%2007%20Cheat%20Sheet.pdf) |
| Module 8: Autonomous Self-Healing & Agentic MLOps | [Open](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-08.html) | [PDF](cheatsheets/1%20Module%2008%20Cheat%20Sheet.pdf) |
| Module 9: Agent2Agent (A2A) & Federated Swarms | [Open](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-09.html) | [PDF](cheatsheets/1%20Module%2009%20Cheat%20Sheet.pdf) |
| Module 10: Sovereign Autonomous Workforces & PhD Capstone | [Open](https://baytalhikmah2026.github.io/agentic-ai-engineering-labs/cheatsheets/module-10.html) | [PDF](cheatsheets/1%20Module%2010%20Cheat%20Sheet.pdf) |

## Module 1: Foundations of Agentic Logic & Determinism

- [Lab 1: Architecting the "Zero-Failure" Local Environment](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-01)
- [Lab 2: The Reasoning Cycle: Implementing the ReAct (Reason + Act) Loop](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-02)
- [Lab 3: Logic Funnels: Forcing Non-Deterministic LLM Outputs](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-03)
- [Lab 4: Personnel File Design: Building Goal-Driven System Prompts](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-04)
- [Lab 5: Handling Stochasticity: Precision Tuning of Temperature, Top-P and Seed](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-05)
- [Lab 6: JSON-RPC 2.0: Mastering the Messaging Standard for Agent Communication](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-06)
- [Lab 7: Recursive Retry Logic: Implementing Max-Depth Guards](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-07)
- [Lab 8: Human-in-the-Loop (HITL): Creating Manual Approval Gates for High-Stakes](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-08)
- [Lab 9: Token Budgeting: Building per-request Cost Monitors and Kill-Switches](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-09)
- [Lab 10: Deploying your First Autonomous "Hello World" Multi-Step Agent](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-10)

## Module 2: Cognitive Memory Architectures & Shared State

- [Lab 11: Thread IDs and Session Affinity: Managing Multi-User Persistence](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-11)
- [Lab 12: Core Memory Implementation: Always-in-Context "RAM"](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-12)
- [Lab 13: Recall Memory: Building Searchable Conversation History](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-13)
- [Lab 14: Archival Memory: Implementing Cold Storage Querying for Historical Data](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-14)
- [Lab 15: Vector DB Ingestion: Metadata-Enriched Chunking with Pinecone & ChromaDB](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-15)
- [Lab 16: Semantic Retrieval: Optimizing RAG with Reranking](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-16)
- [Lab 17: Knowledge Graphing: Entity Resolution and Relationship Mapping](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-17)
- [Lab 18: Summarization Drift: Implementing Raw Record Preservation](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-18)
- [Lab 19: Contextual Compression: Reducing KV Cache Load](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-19)
- [Lab 20: Shared Memory Pools: Architecting the "Digital Blackboard"](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-20)

## Module 3: The Model Context Protocol (MCP) – "USB-C for AI"

- [Lab 21: MCP Host Setup: Configuring Claude Desktop and VS Code](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-21)
- [Lab 22: Building your First MCP Server: Exposing Read-Only SQLite Resources](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-22)
- [Lab 23: MCP Tool Definition: Creating Executable JSON Functions](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-23)
- [Lab 24: Prompt Templates: Architecting Reusable Interaction Patterns](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-24)
- [Lab 25: Capability Discovery: Implementing the MCP Handshake](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-25)
- [Lab 26: Transport Layers: Transitioning from stdio (Local) to Streamable HTTP](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-26)
- [Lab 27: Multi-Server Aggregation: Connecting a Single Client](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-27)
- [Lab 28: Elicitation Logic: Implementing Server-Initiated User Input](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-28)
- [Lab 29: Sampling Patterns: Requesting LLM-Generated Content](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-29)
- [Lab 30: MCP for DevOps: Building a Server to Manage Kubernetes Pods](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-30)

## Module 4: Multi-Agent Orchestration & Design Patterns

- [Lab 31: The Supervisor Pattern: Centralized Command and Control Architectures](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-31)
- [Lab 32: The Adaptive Network Pattern: Peer-to-Peer Agent Collaboration](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-32)
- [Lab 33: Hierarchical Delegation: Architecting "Planner-Builder-Reviewer" Triads](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-33)
- [Lab 34: Reflection Loops: Implementing Self-Correction Gated by a Second-Pass](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-34)
- [Lab 35: Interleaved Planning: Iterative Step-Adjustment based on Tool Feedback](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-35)
- [Lab 36: Dynamic Routing: Conditional Logic for High-Risk vs. Low-Risk](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-36)
- [Lab 37: Ensemble Reasoning: Using Quorums and Voting-Based Decision Making](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-37)
- [Lab 38: KV Cache Compression: Improving Context Efficiency](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-38)
- [Lab 39: Context Fragmentation: Synchronizing Parallel Reasoning Windows](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-39)
- [Lab 40: Avoiding Deadlocks – Implementing Mutexes](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-40)

## Module 5: Confidential Computing & Hardware-Rooted Security

- [Lab 41: TEE Enclave Basics – Using the CPU as the Hardware Root of Trust](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-41)
- [Lab 42: Remote Attestation – Cryptographic Verification of Code Integrity](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-42)
- [Lab 43: Confidential Containers (CoCo) – Running Agent Pods](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-43)
- [Lab 44: NVIDIA Blackwell TEE – Scaling Memory-Encrypted Workloads](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-44)
- [Lab 45: Key Release Policies – Attestation-Gated Secret Management](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-45)
- [Lab 46: Zero-Knowledge Proofs – Verifying Agent Computation](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-46)
- [Lab 47: CRISP Framework – Implementing Rollback Protection](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-47)
- [Lab 48: Secure Partitioned Decoding (SPD) – Splitting LLM Inference](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-48)
- [Lab 49: Air-Gapped Sovereignty – Measured Boot and Offline Attestation](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-49)
- [Lab 50: Performance Tuning – Identifying Socket Interconnect Latency](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-50)

## Module 6: Agentic Commerce & The AP2 Protocol

- [Lab 51: Intent Mandate Signing – Cryptographic Proof of User Instructions](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-51)
- [Lab 52: Cart Mandate Construction – Creating Immutable Records of Items](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-52)
- [Lab 53: Payment Mandate Lifecycle – Linking Intent to Authorization](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-53)
- [Lab 54: Mandate Chaining – Ensuring Hash-Based Reference Integrity](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-54)
- [Lab 55: Human-Not-Present (HNP) Logic](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-55)
- [Lab 56: Merchant Signature Verification](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-56)
- [Lab 57: Stablecoin Integration – Executing Cross-Border Agent Payments](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-57)
- [Lab 58: Dispute Resolution – Utilizing Signed Mandates as Legal Evidence](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-58)
- [Lab 59: Policy Enforcement Points](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-59)
- [Lab 60: Biometric-Gated Authorization](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-60)

## Module 7: AgentOps, Observability & Evaluation

- [Lab 61: Distributed Tracing: Capturing Complete 15+ LLM-Call Execution Paths](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-61)
- [Lab 62: Causal Trajectories: Visualizing Reasoning Chains in LangSmith](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-62)
- [Lab 63: Quality Evaluation: Building "LLM-as-a-Judge" for Subjective Accuracy](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-63)
- [Lab 64: Simulation Engines: Generating Hundreds of Synthetic User Personas](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-64)
- [Lab 65: Drift Detection: Monitoring Behavioral Shifts over Time](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-65)
- [Lab 66: Dataset Curation: Automatically Transforming Production Failures](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-66)
- [Lab 67: Annotation Queues: Prioritizing Anomaly Signals for Human Expert Review](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-67)
- [Lab 68: Cost Accounting – Mapping Token Usage to Specific Agent Tasks for ROI](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-68)
- [Lab 69: CI/CD Integration: Breaking the Build on Regression](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-69)
- [Lab 70: Automated Issue Clustering – Grouping Silent Failures](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-70)

## Module 8: Autonomous Self-Healing & Agentic MLOps

- [Lab 71: Failure Classification—The Diagnostic Engine](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-71)
- [Lab 72: The "Try-Heal-Retry" Loop: Automated Recovery from Python Errors](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-72)
- [Lab 73: Circuit Breakers — Safeguarding the Swarm](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-73)
- [Lab 74: Self-Healing Data Pipelines — The Autonomous ETL](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-74)
- [Lab 75: Automated Diagnosis: Using Metadata and Observability](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-75)
- [Lab 76: Feature Store Maintenance — The Autonomous Data Steward](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-76)
- [Lab 77: Self-Healing CI/CD — The Autonomous DevOps Engineer](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-77)
- [Lab 78: Rollback Automation — The "Surgical" Reversion](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-78)
- [Lab 79: Automatic PR Generation — The Proactive Engineer](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-79)
- [Lab 80: Evolutionary Software Maintenance — The Self-Optimizing Engine](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-80)

## Module 9: Agent2Agent (A2A) & Federated Swarms

- [Lab 81: Agent Card Discovery — The "Business Card" for AI](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-81)
- [Lab 82: The A2A Negotiation Lifecycle — Mastering PROBE & BID](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-82)
- [Lab 83: Contract Commitment — The Immutable Handshake](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-83)
- [Lab 84: Federated Discovery — Building the Decentralized Registry](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-84)
- [Lab 85: Cross-Border Logistics — Multi-Country Agent Swarms](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-85)
- [Lab 86: UX Negotiation — The Adaptive Interface](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-86)
- [Lab 87: Global Reputation Ledgers — Trust Bootstrapping in Open Swarms](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-87)
- [Lab 88: Proof-of-Execution — Verifying the Invisible Workload](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-88)
- [Lab 89: BeeAI Framework — Dynamic Delegation via Requirement Agents](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-89)
- [Lab 90: A2A Security — The Ironclad Handshake](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-90)

## Module 10: Sovereign Autonomous Workforces & PhD Capstone

- [Lab 91: Sovereign VPC Native Architecture — The Data Fortress](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-91)
- [Lab 92: Territorial Residency — The Geofenced Sovereign](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-92)
- [Lab 93: Digital Twin Identity — The Legal Personhood Bridge](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-93)
- [Lab 94: Private LLM Deployment — The Sovereign Inference Engine](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-94)
- [Lab 95: Entity Verification — Hardening Brand Identity](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-95)
- [Lab 96: Strategic Hybrid Models — The Balanced Sovereign](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-96)
- [Lab 97: Physical AI Integration — The Agentic Nervous System](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-97)
- [Lab 98: Sim-to-Real Transfer — Training in the Digital Twin](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-98)
- [Lab 99: Infrastructure Guardrails — Board-Level Compliance](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-99)
- [Lab 100: PhD Capstone: Architecting an End-to-End Sovereign Digital Headquarters](https://github.com/baytalhikmah2026/agentic-ai-engineering-labs/tree/lab-100)

## 🛠️ Running the finished project

The digital headquarters of **Caravan Logistics**: a team of AI agents that plan, book and track
cross-border shipments, built step by step in the course *Agentic AI Engineering: 100 Labs*.

Everything runs on your own computer: Python 3.13 with uv, and local models served by Ollama in Docker.

Start: run `uv sync`, then `docker compose up -d`, then `uv run sovereign-hq check`.

## 🎓 The full course

The videos and the full step-by-step guide for every lab are in the Udemy course [AI Agents Course: 100 Labs from MCP to Multi-Agent](https://www.udemy.com/course/agentic-ai-engineering/) by Bayt Al Hikmah.

---

Stuck on a lab? Ask in the course Q&A, we read every question. 💬 Enjoy the build! 🎉
