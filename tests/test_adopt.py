"""Existing certificates are adopted once. The speaker keeps the CA it already trusts."""

import base64
from collections.abc import Callable
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from grizzlycloud import authority
from test_device_setup import URL, _add, _clock, _port, running
from test_integration import HOST, _identity

ADOPT = URL + "/authority"


def _body(ca: Path, cert: Path, key: Path) -> dict[str, str]:
    values = {"ca": ca, "certificate": cert, "key": key}
    return {name: base64.b64encode(path.read_bytes()).decode() for name, path in values.items()}


def _der_key(source: Path, target: Path) -> Path:
    key = serialization.load_pem_private_key(source.read_bytes(), password=None)
    target.write_bytes(
        key.private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return target


async def test_speaker_connects_without_a_new_ca(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    old = authority.ensure(tmp_path / "teddycloud")
    speaker, speaker_key = _identity(tmp_path, "speaker")
    data, port = tmp_path / "data", _port()
    # TeddyCloud writes DER into a file named .pem.
    body = _body(old.ca, old.cert, _der_key(old.key, tmp_path / "teddy-key.pem"))
    async with running(data) as (_, api):
        reply = await api.post(ADOPT, json=body)
        assert reply.status_code == 201, reply.text
        assert reply.json()["authority"] and reply.json()["imported"]
        assert body["key"][:60] not in reply.text + caplog.text
        await api.post(URL + "/speakers", json=_add(speaker))
        opened = await api.post(URL + "/start", json={"host": HOST, "port": port})
        assert opened.json()["listening"]
        assert (await _clock(port, old.ca, speaker, speaker_key)).startswith(b"HTTP/1.1 200")
        offered = await api.get("/api/setup/authority/ca.der")
        assert offered.content == old.ca_der.read_bytes()
    folder = data / "device-certs"
    names = {path.name for path in folder.iterdir()}
    assert names == {"ca.pem", "ca.der", "server.pem", "server-key.pem", "imported.txt"}
    async with running(data) as (_, api):
        assert (await api.get(URL)).json()["listening"]
        assert (await _clock(port, old.ca, speaker, speaker_key)).startswith(b"HTTP/1.1 200")
        before = {path.name: path.read_bytes() for path in folder.iterdir()}
        again = await api.post(ADOPT, json=body)
        assert again.status_code == 409 and again.json()["detail"] == "import_exists"
        assert {path.name: path.read_bytes() for path in folder.iterdir()} == before
    # Without the marker the missing CA key still counts as damage.
    (folder / "imported.txt").unlink()
    with pytest.raises(authority.AuthorityError):
        authority.ensure(folder)


async def test_unusable_files_leave_nothing_behind(tmp_path: Path) -> None:
    old = authority.ensure(tmp_path / "old")
    other = authority.ensure(tmp_path / "other")
    leaf, leaf_key = _identity(tmp_path, "leaf")
    locked = tmp_path / "locked.pem"
    locked.write_bytes(
        serialization.load_pem_private_key(old.key.read_bytes(), password=None).private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(b"synthetic"),
        )
    )
    data = tmp_path / "data"
    cases: list[tuple[Path, Path, Path, str]] = [
        (leaf, old.cert, old.key, "import_ca_invalid"),
        (old.key, old.cert, old.key, "import_ca_invalid"),
        (old.ca, old.key, old.key, "import_certificate_invalid"),
        (old.ca, old.cert, old.cert, "import_key_invalid"),
        (old.ca, old.cert, locked, "import_key_invalid"),
        (old.ca, old.cert, other.key, "import_key_mismatch"),
        (other.ca, old.cert, old.key, "import_ca_mismatch"),
        (old.ca, leaf, leaf_key, "import_ca_mismatch"),
    ]
    async with running(data) as (_, api):
        for ca, cert, key, code in cases:
            reply = await api.post(ADOPT, json=_body(ca, cert, key))
            assert (reply.status_code, reply.json()["detail"]) == (422, code)
        good = _body(old.ca, old.cert, old.key)
        assert (await api.post(ADOPT, json=good | {"key": "%%%"})).json()["detail"] == "invalid"
        too_big = good | {"key": "A" * 24_001}
        assert (await api.post(ADOPT, json=too_big)).json()["detail"] == "invalid"
        # Clear text over the network, a foreign website and a proxied client are refused.
        lan = {"Origin": "http://192.0.2.10"}
        reply = await api.post("http://192.0.2.10" + ADOPT, json=good, headers=lan)
        assert (reply.status_code, reply.json()["detail"]) == (403, "import_insecure")
        for headers in ({"Origin": "http://evil.example"}, {"Forwarded": "for=10.0.0.9"}):
            assert (await api.post(ADOPT, json=good, headers=headers)).status_code == 403
    assert not [p.name for p in data.iterdir() if "device-certs" in p.name]


async def test_startup_options_block_the_import(tmp_path: Path) -> None:
    old = authority.ensure(tmp_path / "old")
    async with running(tmp_path / "data", managed=False) as (_, api):
        reply = await api.post(ADOPT, json=_body(old.ca, old.cert, old.key))
        assert reply.json()["detail"] == "startup_options"


def test_expired_and_failed_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = authority.ensure(tmp_path / "old")
    parts = {"ca": old.ca.read_bytes(), "cert": old.cert.read_bytes(), "key": old.key.read_bytes()}
    target = tmp_path / "data" / "device-certs"
    target.parent.mkdir()

    def fail(*_: object) -> None:
        raise OSError

    write: Callable[..., None] = authority._write_key
    monkeypatch.setattr(authority, "_write_key", fail)
    with pytest.raises(OSError):
        authority.adopt(target, **parts)
    assert not list(target.parent.iterdir())
    monkeypatch.setattr(authority, "_write_key", write)

    class Later(authority.datetime):
        @classmethod
        def now(cls, tz: object = None) -> "Later":
            return cls(2041, 1, 1, tzinfo=authority.UTC)

    monkeypatch.setattr(authority, "datetime", Later)
    with pytest.raises(authority.ImportRejected, match="import_expired"):
        authority.adopt(target, **parts)
