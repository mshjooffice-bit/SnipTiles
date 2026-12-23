import datetime
import ssl

import pytest
from aiohttp import ClientConnectorCertificateError, ClientSession
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from sniptiles.demo import Demo
from sniptiles.engine import Engine
from sniptiles.lan import LAN, networks
from sniptiles.model import Crop, Layout, Tile


async def test_local_https_checks_chain_and_ip_without_system_changes(tmp_path):
    if not networks():
        pytest.skip("Private IPv4 adapter required")
    iface = networks()[0]
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "SnipTiles test only")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(minutes=5))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(iface.ip)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    keyfile, chain = tmp_path / "key.pem", tmp_path / "chain.pem"
    keyfile.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    chain.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(chain, keyfile)
    d = Demo(0)
    engine = Engine(Layout((Tile(0, Crop(0, 0, 100, 50)),)), {0: (d, d.size)})
    link = LAN(engine, iface, tls=context)
    await link.start()
    try:
        assert link.url.startswith("https://")
        async with ClientSession() as client:
            with pytest.raises(ClientConnectorCertificateError):
                await client.get(link.origin)
            trusted = ssl.create_default_context(cafile=chain)
            async with client.get(link.origin, ssl=trusted) as r:
                assert r.status == 200
                assert "SnipTiles" in await r.text()
    finally:
        await link.close()
