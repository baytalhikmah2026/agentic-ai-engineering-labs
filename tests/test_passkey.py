"""Passkey approval: Dana's fingerprint approves one payment, once; nothing else gets through."""

import pytest

from sovereign_hq.commerce.passkey import ApprovalError, PaymentApprover, SoftwareAuthenticator


def setup(tmp_path):
    phone = SoftwareAuthenticator(tmp_path / "authenticator.json")
    server = PaymentApprover(tmp_path / "approvals.json")
    server.finish_registration(phone.register(server.start_registration()))
    return phone, server


def test_a_registered_passkey_approves_one_payment_once(tmp_path):
    phone, server = setup(tmp_path)
    assert server.state["passkey"]["sign_count"] == 0
    answer = phone.approve(server.start_approval("payment-A"))
    assert server.finish_approval("payment-A", answer) == 1
    with pytest.raises(ApprovalError, match="no approval is waiting"):
        server.finish_approval("payment-A", answer)  # the same yes, sent again
    again = SoftwareAuthenticator(tmp_path / "authenticator.json")  # the phone after a restart
    assert again.sign_count == 1


def test_a_yes_for_another_payment_or_without_fingerprint_is_refused(tmp_path):
    phone, server = setup(tmp_path)
    challenge_a = server.start_approval("payment-A")
    server.start_approval("payment-B")
    with pytest.raises(ApprovalError, match="WebAuthn check failed"):
        server.finish_approval("payment-B", phone.approve(challenge_a))  # A's yes used for B
    no_finger = phone.approve(server.start_approval("payment-C"), fingerprint_ok=False)
    with pytest.raises(ApprovalError, match="User verification is required"):
        server.finish_approval("payment-C", no_finger)
