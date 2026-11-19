"""Zero-knowledge proofs: prove you know a secret number without revealing it.

Schnorr's proof made non-interactive with the Fiat-Shamir trick, in the 2048-bit MODP group of
RFC 3526: a safe prime P = 2Q + 1, and the generator 2, whose powers repeat after Q steps.
"""

import hashlib
import secrets

from pydantic import BaseModel

P = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74"
    "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F1437"
    "4FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF05"
    "98DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB"
    "9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF695581718"
    "3995497CEA956AE515D2261898FA051015728E5A8AACAA68FFFFFFFFFFFFFFFF",
    16,
)
Q = (P - 1) // 2
G = 2


def keygen() -> tuple[int, int]:
    """A secret x and its public number y = G^x mod P. Finding x from y is the hard problem."""
    secret = secrets.randbelow(Q - 1) + 1
    return secret, pow(G, secret, P)


class Proof(BaseModel):
    """The whole proof: two numbers, written in hex. Neither one reveals the secret."""

    commitment: str  # t = G^r mod P, for a random r used only once
    response: str  # s = r + c * x mod Q


def _challenge(public: int, commitment: int, statement: str) -> int:
    """Fiat-Shamir: a hash plays the verifier and picks the challenge c."""
    data = f"{G}|{public:x}|{commitment:x}|{statement}".encode()
    return int.from_bytes(hashlib.sha256(data).digest()) % Q


def prove(secret: int, public: int, statement: str) -> Proof:
    r = secrets.randbelow(Q - 1) + 1
    commitment = pow(G, r, P)
    c = _challenge(public, commitment, statement)
    return Proof(commitment=f"{commitment:x}", response=f"{(r + c * secret) % Q:x}")


def verify(public: int, statement: str, proof: Proof) -> bool:
    """Check G^s == t * y^c (mod P), after checking every number is in the right range and group."""
    try:
        t, s = int(proof.commitment, 16), int(proof.response, 16)
    except ValueError:
        return False
    if not (1 < public < P and 1 < t < P and 0 <= s < Q):
        return False
    if pow(public, Q, P) != 1 or pow(t, Q, P) != 1:
        return False
    c = _challenge(public, t, statement)
    return pow(G, s, P) == (t * pow(public, c, P)) % P
