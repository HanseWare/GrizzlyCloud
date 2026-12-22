"""Use a private high port on loopback. No external DNS or client configuration."""

import dns.asyncquery
import dns.flags
import dns.message
import dns.rcode
import pytest

from lab.box_dns import Record, serve

HOST = "127.0.0.1"
NAME = "speaker.test"
RECORD = Record(HOST, NAME, "127.0.0.2")


def test_restricted_client_and_name() -> None:
    query = dns.message.make_query(NAME, "A")
    assert RECORD.reply("127.0.0.3", query.to_wire()) is None
    assert RECORD.reply(HOST, b"bad") is None
    assert RECORD.reply(HOST, dns.message.make_response(query).to_wire()) is None
    with pytest.raises(ValueError):
        Record(HOST, "*.test", HOST)
    with pytest.raises(ValueError):
        Record(HOST, NAME, "0.0.0.0")


async def test_dns_on_loopback() -> None:
    async with serve(RECORD, HOST, 0) as port:
        for method in (dns.asyncquery.udp, dns.asyncquery.tcp):
            response = await method(
                dns.message.make_query("SPEAKER.test.", "A"), HOST, port=port, timeout=2
            )
            assert response.answer[0].ttl == 0
            assert response.answer[0][0].to_text() == "127.0.0.2"
            assert response.flags & dns.flags.AA and not response.flags & dns.flags.RA
            ipv6 = await method(dns.message.make_query(NAME, "AAAA"), HOST, port=port, timeout=2)
            assert not ipv6.answer and ipv6.rcode() == dns.rcode.NOERROR
            other = await method(
                dns.message.make_query("other.test", "A"), HOST, port=port, timeout=2
            )
            assert not other.answer and other.rcode() == dns.rcode.REFUSED
