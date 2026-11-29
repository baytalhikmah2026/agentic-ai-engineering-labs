"""Run inside the sealed network: the private model server, its air gap, and four agents at once.

Usage (from compose): python /bench.py http://ollama-private:11434 qwen3.5:4b
"""

import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE, MODEL = sys.argv[1], sys.argv[2]
BRIEFING = (
    "You are the dispatcher of Caravan Logistics. Shipments travel by reefer truck between "
    "Rotterdam, Antwerp, Istanbul, Riyadh and Dubai. Answer in one or two short sentences."
)
QUESTIONS = [
    "Which documents does a reefer truck need at the Turkish border?",
    "Why do we pre-cool a reefer before loading insulin?",
    "What should a driver do if the reefer alarm goes off?",
    "How early should we book a slot at the Dubai port?",
]


def call(path: str, body: dict | None = None, timeout: float = 300) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    request = urllib.request.Request(BASE + path, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read())


def ask(question: str) -> tuple[str, float, int]:
    start = time.perf_counter()
    reply = call(
        "/api/chat",
        {
            "model": MODEL,
            "think": False,
            "stream": False,
            "messages": [
                {"role": "system", "content": BRIEFING},
                {"role": "user", "content": question},
            ],
            "options": {"num_predict": 60},
        },
    )
    return question, time.perf_counter() - start, reply["eval_count"]


print(f"Private model server {call('/api/version')['version']} at {BASE}")
try:
    call("/api/pull", {"model": "qwen3.5:2b", "stream": False}, timeout=60)
    print("Pull: WORKED. This server can reach the internet!")
except (urllib.error.URLError, OSError) as error:
    print(f"Pull: refused, the server has no way out ({error.__class__.__name__})")

ask(QUESTIONS[0])  # load the model into memory first, so the timings below are only thinking
start = time.perf_counter()
for question in QUESTIONS:
    ask(question)
one_by_one = time.perf_counter() - start
start = time.perf_counter()
with ThreadPoolExecutor(len(QUESTIONS)) as pool:
    results = list(pool.map(ask, QUESTIONS))
together = time.perf_counter() - start
for question, seconds, tokens in results:
    print(f"{seconds:5.1f} s  {tokens:3d} tokens  {question}")
print(f"One after another: {one_by_one:.1f} s. Four agents together: {together:.1f} s.")
