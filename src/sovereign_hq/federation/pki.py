"""The federation's certificates: one certificate authority, short-lived server and client certs.

Mutual TLS means both sides of a connection show a certificate and check the other's. Every
certificate here is signed by the federation's CA, lives for 30 days, and is renewed a week
before it expires, so agents never stop working because a certificate ran out.
"""

import ipaddress
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ec import SECP256R1, EllipticCurvePrivateKey
from cryptography.hazmat.primitives.asymmetric.ec import generate_private_key as ec_key
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

LEAF_DAYS = 30
RENEW_BEFORE_DAYS = 7


def key_usage(digital_signature: bool, cert_sign: bool) -> x509.KeyUsage:
    """What a key may be used for. Python 3.13's strict TLS checks expect this to be set."""
    return x509.KeyUsage(
        digital_signature=digital_signature,
        content_commitment=False,
        key_encipherment=False,
        data_encipherment=False,
        key_agreement=False,
        key_cert_sign=cert_sign,
        crl_sign=cert_sign,
        encipher_only=False,
        decipher_only=False,
    )


CA_USAGE = key_usage(digital_signature=True, cert_sign=True)
LEAF_USAGE = key_usage(digital_signature=True, cert_sign=False)


def name(common_name: str) -> x509.Name:
    return x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Caravan Federation"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ]
    )


def write_pair(
    folder: Path, stem: str, key: EllipticCurvePrivateKey, cert: x509.Certificate
) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    pem_key = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    (folder / f"{stem}.key").write_bytes(pem_key)
    (folder / f"{stem}.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def load_cert(path: Path) -> x509.Certificate:
    return x509.load_pem_x509_certificate(path.read_bytes())


def make_ca(folder: Path, now: datetime) -> None:
    """A self-signed certificate authority, valid for one year."""
    key = ec_key(SECP256R1())
    subject = name("Caravan Federation CA")
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(CA_USAGE, critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    write_pair(folder, "ca", key, cert)


def issue(
    folder: Path, stem: str, common_name: str, server: bool, now: datetime, days: int = LEAF_DAYS
) -> x509.Certificate:
    """A certificate signed by the CA: for a server (localhost) or for a client agent."""
    ca_key = serialization.load_pem_private_key((folder / "ca.key").read_bytes(), password=None)
    if not isinstance(ca_key, EllipticCurvePrivateKey):
        raise ValueError("the CA key is not an EC key")
    ca_cert = load_cert(folder / "ca.crt")
    key = ec_key(SECP256R1())
    usage = ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH
    builder = (
        x509.CertificateBuilder()
        .subject_name(name(common_name))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(LEAF_USAGE, critical=True)
        .add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False
        )
    )
    if server:
        names = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
        builder = builder.add_extension(x509.SubjectAlternativeName(names), critical=False)
    cert = builder.sign(ca_key, hashes.SHA256())
    write_pair(folder, stem, key, cert)
    return cert


def init_pki(folder: Path, client_name: str, now: datetime) -> None:
    """CA, a server certificate for localhost, and a client certificate for our agent."""
    make_ca(folder, now)
    issue(folder, "server", "localhost", server=True, now=now)
    issue(folder, "client", client_name, server=False, now=now)


def days_left(cert: x509.Certificate, now: datetime) -> float:
    return (cert.not_valid_after_utc - now).total_seconds() / 86400


def needs_rotation(cert: x509.Certificate, now: datetime) -> bool:
    return days_left(cert, now) <= RENEW_BEFORE_DAYS


def rotate(folder: Path, client_name: str, check_at: datetime | None = None) -> list[str]:
    """Renew every certificate that expires within a week of check_at (default: now)."""
    now = datetime.now(UTC)
    renewed = []
    for stem, common_name, server in (
        ("server", "localhost", True),
        ("client", client_name, False),
    ):
        if needs_rotation(load_cert(folder / f"{stem}.crt"), check_at or now):
            issue(folder, stem, common_name, server=server, now=now)
            renewed.append(stem)
    return renewed
