"""Temporary authoritative DNS for one privately named speaker on a test DHCP lease."""

import argparse
import asyncio
import ipaddress
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import cast

import dns.exception
import dns.flags
import dns.message
import dns.name
import dns.opcode
import dns.rcode
import dns.rdataclass
import dns.rdatatype
import dns.rrset

log = logging.getLogger(__name__)


def _local_v4(value: str) -> str:
    addr = ipaddress.IPv4Address(value)
    if not (
        addr.is_loopback
        or any(
            addr in ipaddress.ip_network(block)
            for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        )
    ):
        raise ValueError("Provide a specific loopback or private IPv4 address")
    return str(addr)


@dataclass(frozen=True)
class Record:
    client: str
    hostname: str
    address: str

    def __post_init__(self) -> None:
        _local_v4(self.client)
        _local_v4(self.address)
        name = dns.name.from_text(self.hostname)
        if len(name.labels) < 3 or b"*" in name.labels:
            raise ValueError("Use the full local hostname")

    def reply(self, source: str, packet: bytes) -> bytes | None:
        if source != self.client or len(packet) > 1232:
            return None
        try:
            request = dns.message.from_wire(packet)
            if (
                request.flags & dns.flags.QR
                or request.opcode() != dns.opcode.QUERY
                or len(request.question) != 1
            ):
                return None
            question = request.question[0]
            response = dns.message.make_response(request, recursion_available=False)
            if (
                question.name != dns.name.from_text(self.hostname)
                or question.rdclass != dns.rdataclass.IN
            ):
                response.set_rcode(dns.rcode.REFUSED)
            else:
                response.flags |= dns.flags.AA
                if question.rdtype == dns.rdatatype.A:
                    response.answer.append(
                        dns.rrset.from_text(question.name, 0, "IN", "A", self.address)
                    )
                    log.info("Answered the test speaker's IPv4 query")
            return response.to_wire(max_size=512)
        except (dns.exception.DNSException, ValueError):
            return None


class _UDP(asyncio.DatagramProtocol):
    def __init__(self, record: Record):
        self.record = record

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = cast(asyncio.DatagramTransport, transport)

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if payload := self.record.reply(addr[0], data):
            self.transport.sendto(payload, addr)


@asynccontextmanager
async def serve(record: Record, bind: str, port: int) -> AsyncIterator[int]:
    """Never bind a wildcard, forward queries or change the host's DNS settings."""
    _local_v4(bind)

    async def tcp(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            peer = writer.get_extra_info("peername")[0]
            if peer != record.client:
                return
            async with asyncio.timeout(3):
                size = int.from_bytes(await reader.readexactly(2), "big")
                if 0 < size <= 1232:
                    result = record.reply(peer, await reader.readexactly(size))
                    if result:
                        writer.write(len(result).to_bytes(2, "big") + result)
                        await writer.drain()
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    async with await asyncio.start_server(tcp, bind, port, backlog=4) as server:
        actual = server.sockets[0].getsockname()[1]
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: _UDP(record), local_addr=(bind, actual)
        )
        try:
            yield actual
        finally:
            transport.close()


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", type=_local_v4, required=True)
    parser.add_argument("--client", type=_local_v4, required=True)
    parser.add_argument("--name", required=True, help="Local speaker server hostname")
    parser.add_argument(
        "--address", type=_local_v4, required=True, help="GrizzlyCloud IPv4 address"
    )
    parser.add_argument("--port", type=int, default=53)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    record = Record(args.client, args.name, args.address)
    async with serve(record, args.bind, args.port) as port:
        log.info("Single-client lab DNS active on port %d. Press Ctrl+C to stop.", port)
        await asyncio.Event().wait()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
