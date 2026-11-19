"""Partitioned inference: private details never leave the enclave, and come back in the answer."""

from sovereign_hq.llm.client import LLMReply
from sovereign_hq.trust.partition import PartitionedInference, Redactor

REQUEST = (
    "Write to Nordwind Pharma (anna.berg@nordwind-pharma.example, +31 10 555 0142): the vaccines "
    "on SHP-1003 wait for a carrier, and the refund goes to NL91 ABNA 0417 1643 00. "
    "Copy Nordwind Pharma's accounts team."
)
PRIVATE = ["Nordwind Pharma", "anna.berg@", "555 0142", "NL91 ABNA"]


class EchoModel:
    """Stands in for the model outside the enclave: answers using the placeholders it was given."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    def chat(self, messages, **_):
        self.seen.append(messages[-1]["content"])
        text = "Dear [CUSTOMER_1], your refund goes to [IBAN_1]. We will call [PHONE_1]."
        return LLMReply(text=text, prompt_tokens=50, completion_tokens=20)


def test_private_details_become_placeholders_and_come_back():
    redactor = Redactor(["Nordwind Pharma", "Atlas Machinery"])
    redacted, mapping = redactor.redact(REQUEST)
    assert redacted.count("[CUSTOMER_1]") == 2  # the same customer keeps the same placeholder
    assert "[EMAIL_1]" in redacted and "[PHONE_1]" in redacted and "[IBAN_1]" in redacted
    assert "SHP-1003" in redacted  # shipment IDs are not private
    assert not any(item in redacted for item in PRIVATE)
    assert Redactor.restore(redacted, mapping) == REQUEST


def test_only_placeholders_cross_the_boundary():
    model = EchoModel()
    result = PartitionedInference(model, Redactor(["Nordwind Pharma"])).ask(REQUEST)
    assert result.private_items == 4
    assert not any(item in text for text in result.crossed + model.seen for item in PRIVATE)
    expected = "Dear Nordwind Pharma, your refund goes to NL91 ABNA 0417 1643 00."
    assert result.answer.startswith(expected)
    assert result.answer.endswith("We will call +31 10 555 0142.")
