"""Contextual compression: keep the sentences that matter for the goal, never the critical rules."""

import re
from collections.abc import Callable
from dataclasses import dataclass

from sovereign_hq.llm.budget import estimate_tokens

# Sentences with these words are instructions or rules: they are always kept.
CRITICAL = re.compile(r"\b(never|must|only|always|do not|don't)\b", re.IGNORECASE)
# Details worth a bonus: IDs such as SHP-1003, and numbers.
DETAIL = re.compile(r"[A-Z]{3}-\d+|\d")
# Filler words that add length but no meaning.
FILLER = re.compile(
    r"\s*\b(basically|really|very|just|actually|quite|simply|literally)\b", re.IGNORECASE
)
COMMON = {"a", "an", "and", "are", "at", "for", "in", "is", "it", "of", "on", "or", "the", "to"}
COMMON |= {"what", "which", "who", "how", "does", "do", "can", "we", "our", "this", "that"}


@dataclass(frozen=True)
class Compressed:
    text: str
    before_tokens: int
    after_tokens: int


def words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in COMMON}


def split_sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", text) if part.strip()]


def importance(sentence: str, goal_words: set[str]) -> int:
    """Importance score: words shared with the goal, plus 2 for an ID or a number."""
    return len(words(sentence) & goal_words) + (2 if DETAIL.search(sentence) else 0)


def compress(text: str, goal: str, ratio: float) -> Compressed:
    """Keep the critical and the most important sentences, in their order, within the budget."""
    sentences = split_sentences(text)
    budget = len(text) * ratio
    goal_words = words(goal)
    keep = {i for i, sentence in enumerate(sentences) if CRITICAL.search(sentence)}
    used = sum(len(sentences[i]) for i in keep)
    ranked = sorted(
        range(len(sentences)), key=lambda i: importance(sentences[i], goal_words), reverse=True
    )
    for i in ranked:
        if i not in keep and used + len(sentences[i]) <= budget:
            keep.add(i)
            used += len(sentences[i])
    if not keep and ranked:
        keep.add(ranked[0])
    kept = " ".join(FILLER.sub("", sentences[i]) for i in sorted(keep))
    before = estimate_tokens([{"content": text}])
    return Compressed(kept, before, estimate_tokens([{"content": kept}]))


def make_compressor(over: int, ratio: float) -> Callable[[str, str], str]:
    """A function for the agent: compress tool results longer than `over` characters."""

    def apply(text: str, goal: str) -> str:
        if over == 0 or len(text) <= over:
            return text
        result = compress(text, goal, ratio)
        note = f"[compressed from about {result.before_tokens} to {result.after_tokens} tokens]"
        return f"{result.text}\n{note}"

    return apply
