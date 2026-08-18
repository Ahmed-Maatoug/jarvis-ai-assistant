"""Self-signed TLS for the LAN console.

Browsers only grant microphone access on a secure origin, and `localhost` is the
only plaintext exception — so reaching Jarvis from a phone over the LAN requires
HTTPS. A public CA can't issue for a private IP, so we mint our own certificate
and the browser shows a one-time warning you accept per device.

The certificate covers localhost plus every LAN address found at generation
time, so the same file works from the PC and the phone.
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import socket
from pathlib import Path

from . import logging as jlog

log = jlog.get(__name__)

CERT_DIR = Path("config/certs")
CERT_FILE = CERT_DIR / "jarvis-cert.pem"
KEY_FILE = CERT_DIR / "jarvis-key.pem"


def lan_addresses() -> list[str]:
    """Best-effort list of this machine's IPv4 addresses."""
    addrs: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addrs.add(info[4][0])
    except socket.gaierror:
        pass
    # The routing trick finds the address actually used to reach the network,
    # which getaddrinfo sometimes misses on multi-adapter Windows boxes.
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            addrs.add(s.getsockname()[0])
        finally:
            s.close()
    except OSError:
        pass
    return sorted(a for a in addrs if not a.startswith("127."))


def primary_lan_ip() -> str:
    # Prefer a normal private LAN range over Hyper-V/WSL virtual switches,
    # which otherwise win and give you a URL the phone cannot reach.
    candidates = lan_addresses()
    for a in candidates:
        if a.startswith("192.168."):
            return a
    for a in candidates:
        if a.startswith("10."):
            return a
    return candidates[0] if candidates else "127.0.0.1"


def ensure_cert(force: bool = False) -> tuple[Path, Path]:
    """Create the cert/key if missing. Returns (cert_path, key_path)."""
    if CERT_FILE.exists() and KEY_FILE.exists() and not force:
        return CERT_FILE, KEY_FILE

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    CERT_DIR.mkdir(parents=True, exist_ok=True)

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "JARVIS")])

    alt: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    for addr in lan_addresses():
        try:
            alt.append(x509.IPAddress(ipaddress.ip_address(addr)))
        except ValueError:
            continue

    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName(alt), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )

    KEY_FILE.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    CERT_FILE.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    log.info("tls.cert_created", path=str(CERT_FILE), addresses=lan_addresses())
    return CERT_FILE, KEY_FILE
