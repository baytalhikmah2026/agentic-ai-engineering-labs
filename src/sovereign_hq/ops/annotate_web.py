"""A small web page for the experts: open cases, highest priority first, thumbs up or down."""

from html import escape
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from sovereign_hq.ops.annotate import AnnotationQueue, Vote

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Caravan annotation queue</title>
<style>
body {{ font-family: system-ui, sans-serif; max-width: 860px; margin: 2rem auto; }}
.case {{ border: 1px solid #ccc; border-radius: 8px; padding: 1rem; margin: 1rem 0; }}
.meta {{ color: #555; font-size: 0.9rem; }}
button {{ font-size: 1.2rem; margin-right: 0.5rem; }}
</style></head><body>
<h1>Annotation queue</h1>
<p>Your name: <input id="who" value="alice"> Is each case a good regression test?</p>
{cases}
<script>
async function vote(id, choice) {{
  const who = document.getElementById("who").value.trim().toLowerCase();
  const answer = await fetch("/vote", {{
    method: "POST",
    headers: {{"Content-Type": "application/json"}},
    body: JSON.stringify({{case_id: id, annotator: who, vote: choice}})
  }});
  const data = await answer.json();
  document.getElementById("s-" + id).textContent = answer.ok ? data.status : "not saved";
}}
</script></body></html>"""

CASE = """<div class="case">
<div class="meta">{case_id} · priority {priority:.1f} · {category}</div>
<p><b>User:</b> {message}</p>
<p><b>Should:</b> {expected}</p>
<p><b>Went wrong:</b> {problems}</p>
<button onclick="vote('{case_id}', 'up')">Good test</button>
<button onclick="vote('{case_id}', 'down')">Not useful</button>
<span id="s-{case_id}">open</span>
</div>"""


class Ballot(BaseModel):
    case_id: str = Field(pattern=r"^[0-9a-f]{16}$")
    annotator: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,30}$")
    vote: Vote


def render(cases: list[dict[str, Any]]) -> str:
    blocks = [
        CASE.format(
            case_id=case["case_id"],
            priority=case["priority"],
            category=escape(case["category"]),
            message=escape(case["body"]["user_message"]),
            expected=escape(case["body"]["expected_behaviour"]),
            problems=escape("; ".join(case["body"]["problems"])),
        )
        for case in cases
    ]
    return PAGE.format(cases="\n".join(blocks) or "<p>Nothing to review.</p>")


def annotation_app(queue: AnnotationQueue) -> FastAPI:
    app = FastAPI(title="Caravan annotation queue")

    @app.get("/", response_class=HTMLResponse)
    def page() -> str:
        return render(queue.open_cases())

    @app.post("/vote")
    def cast(ballot: Ballot) -> dict[str, str]:
        try:
            status = queue.vote(ballot.case_id, ballot.annotator, ballot.vote)
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None
        return {"case_id": ballot.case_id, "status": status}

    return app
