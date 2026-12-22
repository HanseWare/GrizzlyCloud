"""Byte order at the NFC, filesystem and RTNL boundaries."""

import re
from dataclasses import dataclass


def _parse(text: str) -> bytes:
    if not isinstance(text, str) or not re.fullmatch(r"[a-fA-F0-9]{16}", text):
        raise ValueError("Expected 16 hexadecimal digits")
    return bytes.fromhex(text)


@dataclass(frozen=True, slots=True)
class UID:
    value: int

    def __post_init__(self) -> None:
        if type(self.value) is not int or not 0 <= self.value < 2**64:
            raise ValueError("Expected an unsigned 64-bit integer")

    @classmethod
    def from_int(cls, number: int) -> "UID":
        return cls(number)

    @classmethod
    def from_uid(cls, text: str) -> "UID":
        return cls(int.from_bytes(_parse(text), "big"))

    @classmethod
    def from_ruid(cls, text: str) -> "UID":
        return cls(int.from_bytes(_parse(text), "little"))

    @classmethod
    def from_rtnl(cls, data: bytes) -> "UID":
        # RTNL transmits the low word first, each word most significant byte first.
        if len(data) != 8:
            raise ValueError("Expected exactly two 32-bit words")
        return cls(int.from_bytes(data[4:] + data[:4], "big", signed=False))

    @property
    def uid(self) -> str:
        return f"{self.value:016X}"

    @property
    def ruid(self) -> str:
        return self.value.to_bytes(8, "little").hex()
