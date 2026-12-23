"""The certificate of LAN sharing without the openssl program."""

from __future__ import annotations

import datetime
import ipaddress
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from .private_files import write_private


def describe(cert: Path) -> tuple[float, float, set[str]] | None:
    """Same answer as tls.describe."""
    try:
        found = x509.load_pem_x509_certificate(cert.read_bytes())
        names = found.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except (OSError, ValueError, x509.ExtensionNotFound):
        return None
    return (
        found.not_valid_before_utc.timestamp(),
        found.not_valid_after_utc.timestamp(),
        {f"DNS:{n}" for n in names.get_values_for_type(x509.DNSName)}
        | {f"IP Address:{a}" for a in names.get_values_for_type(x509.IPAddress)},
    )


def make(host: str, addresses: list[str], cert: Path, key: Path) -> None:
    """A certificate that signs itself, and its key (EC P-256)."""
    from .tls import DAYS, wanted_names

    secret = ec.generate_private_key(ec.SECP256R1())
    # A common name holds 64 characters at most; browsers only read the others.
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host[:64])])
    names: list[x509.GeneralName] = []
    for name in sorted(wanted_names(addresses)):
        kind, _, value = name.partition(":")
        names.append(
            x509.DNSName(value) if kind == "DNS" else x509.IPAddress(ipaddress.ip_address(value))
        )
    now = datetime.datetime.now(datetime.UTC)
    made = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(secret.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=DAYS))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(secret, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    write_private(
        key,
        secret.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
    )
    write_private(cert, made.public_bytes(pem))
