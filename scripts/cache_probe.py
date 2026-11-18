"""Measure Ollama's prompt cache: the same start of a prompt is only processed once."""

from sovereign_hq.agent.profiles import load_profile
from sovereign_hq.agent.prompts import build_system_prompt
from sovereign_hq.agent.toolbox import build_toolbox
from sovereign_hq.core.settings import get_settings
from sovereign_hq.llm.client import LLM


def main() -> None:
    settings = get_settings()
    profile = load_profile("dispatcher", settings.profiles_dir)
    tools = build_toolbox(settings, "ops")
    system = build_system_prompt(profile, [tools[name] for name in profile.allowed_tools])
    llm = LLM(settings)
    calls = [
        ("1. first call", system, "Which carriers have cooled transport?"),
        ("2. same start", system, "Which carrier is the cheapest?"),
        ("3. changed start", "Today is a busy day.\n" + system, "Which carrier is the cheapest?"),
    ]
    print(f"{'Call':<18}{'Prompt tokens':>15}{'Processed now':>15}{'Prompt ms':>11}")
    for label, prompt, question in calls:
        messages = [{"role": "system", "content": prompt}, {"role": "user", "content": question}]
        reply = llm.chat(messages, options={"num_predict": 1})
        print(
            f"{label:<18}{reply.prompt_tokens:>15}{reply.evaluated_prompt_tokens:>15}"
            f"{reply.prompt_ms:>11.0f}"
        )


if __name__ == "__main__":
    main()
