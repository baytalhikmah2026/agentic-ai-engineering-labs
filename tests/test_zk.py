"""Zero-knowledge proofs: the right claim verifies; any other claim, key or number does not."""

from sovereign_hq.trust.zk import G, P, Q, keygen, prove, verify

CLAIM = "pricing d3e4a5bdecdfb7d4: 1100 km x 12 pallets = 1754.66 EUR"


def test_the_group_and_an_honest_proof():
    assert P == 2 * Q + 1
    assert pow(G, Q, P) == 1
    secret, public = keygen()
    proof = prove(secret, public, CLAIM)
    assert verify(public, CLAIM, proof)
    again = prove(secret, public, CLAIM)
    assert again.commitment != proof.commitment  # a fresh random r every time
    assert f"{secret:x}" not in proof.model_dump_json()


def test_other_claims_keys_and_numbers_fail():
    secret, public = keygen()
    proof = prove(secret, public, CLAIM)
    assert not verify(public, CLAIM.replace("1754.66", "1654.66"), proof)
    _, stranger = keygen()
    assert not verify(stranger, CLAIM, proof)
    bent = proof.model_copy(update={"response": f"{(int(proof.response, 16) + 1) % Q:x}"})
    assert not verify(public, CLAIM, bent)
    assert not verify(public, CLAIM, proof.model_copy(update={"commitment": "zz"}))
