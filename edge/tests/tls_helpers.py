# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wegwerf-CA und Serverzertifikat für Tests."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


def _name(text: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])


def ca_und_server(ordner: Path, hostname: str) -> tuple[Path, Path]:
    """Legt ``ca.crt`` und ``server.pem`` (Zertifikat und Schlüssel) an."""
    jetzt = datetime.now(UTC)
    ca_schluessel = ec.generate_private_key(ec.SECP256R1())
    server_schluessel = ec.generate_private_key(ec.SECP256R1())

    def bauen(
        subject: str, schluessel: ec.EllipticCurvePrivateKey, erweiterung: x509.ExtensionType
    ) -> x509.Certificate:
        return (
            x509.CertificateBuilder()
            .subject_name(_name(subject))
            .issuer_name(_name("Test-CA"))
            .public_key(schluessel.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(jetzt - timedelta(minutes=5))
            .not_valid_after(jetzt + timedelta(days=1))
            .add_extension(erweiterung, critical=isinstance(erweiterung, x509.BasicConstraints))
            .sign(ca_schluessel, hashes.SHA256())
        )

    ca = bauen("Test-CA", ca_schluessel, x509.BasicConstraints(ca=True, path_length=None))
    server = bauen(
        hostname, server_schluessel, x509.SubjectAlternativeName([x509.DNSName(hostname)])
    )
    pem = serialization.Encoding.PEM
    ca_datei, server_datei = ordner / "ca.crt", ordner / "server.pem"
    ca_datei.write_bytes(ca.public_bytes(pem))
    server_datei.write_bytes(
        server.public_bytes(pem)
        + server_schluessel.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    return ca_datei, server_datei
