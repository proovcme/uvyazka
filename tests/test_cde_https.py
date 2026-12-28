"""Loopback integration with an ephemeral trust anchor. No OS trust changes."""
import base64
from datetime import datetime, timezone, timedelta
from io import BytesIO
from ipaddress import ip_address
import secrets
import ssl

import pytest

from tools.cde_demo import webdav
from uvyazka import cde, cde_publish
from uvyazka.core import Workspace


def test_https_authorized_publication(tmp_path,monkeypatch):
    x509=pytest.importorskip("cryptography.x509")
    from cryptography.hazmat.primitives import hashes,serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,"localhost")])
    now=datetime.now(timezone.utc)
    certificate=(x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]),critical=False)
        .sign(key,hashes.SHA256()))
    cert=tmp_path/"test.pem"
    private=tmp_path/"test.key"
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
    server=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert,private)
    secret=secrets.token_urlsafe(24)
    users={"Basic "+base64.b64encode((mode+":"+secret).encode()).decode():mode for mode in ("reader","writer")}
    root=tmp_path/"project"
    root.mkdir()
    ws=Workspace(tmp_path/"data")
    ws.create_project("test","Учебный проект",root)
    def run(user,action,**kw):
        return cde.access(ws,"test",user=user,password=secret,action=action,**kw)
    with webdav(server,users) as (url,files):
        connect=dict(name="Учебная папка",address=url,kind="webdav")
        with pytest.raises(ValueError):
            run("reader","connect",**connect)
        monkeypatch.setattr(ssl,"_create_default_https_context",
                            lambda *args,**kw:ssl.create_default_context(cafile=str(cert)))
        with pytest.raises(ValueError):
            cde.access(ws,"test",action="connect",**connect)
        source=run("reader","connect",**connect)["source"]["id"]
        item=cde_publish.draft(ws,"test",source,"sample.txt",None,BytesIO(b"demo"),4)
        args=dict(issue=item["issue"],source_id=source,recipient="ПТО",reason="Тест")
        run("reader","share",**args)
        assert run("reader","publish",**args)["state"]=="shared"
        assert "sample.txt" not in files
        assert run("writer","publish",**args)["state"]=="published"
        assert files["sample.txt"]==b"demo"
        assert secret not in str(cde.inventory(ws,"test",source))
        assert secret.encode() not in ws.db_path("test").read_bytes()
