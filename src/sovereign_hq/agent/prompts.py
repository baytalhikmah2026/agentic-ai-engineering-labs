"""The prompt builder: turns a personnel file and its tools into a system prompt."""

from collections.abc import Iterable

from sovereign_hq.agent.profiles import AgentProfile
from sovereign_hq.agent.tools import Tool

TEMPLATE = """# Persona
{persona}
Role: {role}

# Goal
{goal}

# Boundaries (never break these)
{boundaries}
- Only use the tools listed below. If a request is outside your goal or boundaries,
  give a final_answer that says so and names who can help.

{memory}# Tools you may use
{tools}

# Reply format
Reply with one JSON object and nothing else:
- "thought": what you should do next
- "action": the tool name, one of [{names}], or null when you give the final answer
- "action_input": the tool input as a JSON object, {{}} when there is no action
- "final_answer": the answer for the user, or null while you still need a tool

Use a tool before you answer. Every fact in your final answer must come from an observation.
Style of the final answer: {style}"""


def build_system_prompt(profile: AgentProfile, tools: Iterable[Tool], memory: str = "") -> str:
    """Fill the Persona-Goal-Boundary template for one agent, with its core memory if any."""
    tools = list(tools)
    return TEMPLATE.format(
        persona=profile.persona,
        role=profile.role,
        goal=profile.goal,
        boundaries="\n".join(f"- {rule}" for rule in profile.boundaries),
        tools="\n".join(tool.describe() for tool in tools),
        names=", ".join(tool.name for tool in tools),
        style=profile.style or "clear and short",
        memory=f"{memory}\n\n" if memory else "",
    )
