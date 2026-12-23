"""Wire-only protobuf adapters for the CC3200 inventory and telemetry protocols."""

from dataclasses import dataclass
from typing import Any

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.message import DecodeError

from .uid import UID


def _messages() -> tuple[Any, Any, Any]:
    """Build the minimal interoperable field set once, without a protoc dependency."""
    field = descriptor_pb2.FieldDescriptorProto
    schema = descriptor_pb2.FileDescriptorProto(name="speaker.proto", syntax="proto2")
    inventory = schema.message_type.add(name="Inventory")
    entry = schema.message_type.add(name="Entry")
    reply = schema.message_type.add(name="Reply")
    telemetry = schema.message_type.add(name="Telemetry")
    trace = schema.message_type.add(name="Trace")
    action = schema.message_type.add(name="Action")

    def required(message: Any, number: int, name: str, kind: int) -> None:
        message.field.add(number=number, name=name, type=kind, label=field.LABEL_REQUIRED)

    inventory.field.add(
        number=1,
        name="entries",
        type=field.TYPE_MESSAGE,
        type_name=".Entry",
        label=field.LABEL_REPEATED,
    )
    required(entry, 1, "uid", field.TYPE_FIXED64)
    required(entry, 2, "audio_id", field.TYPE_FIXED32)
    reply.field.add(number=1, name="stale", type=field.TYPE_FIXED64, label=field.LABEL_REPEATED)
    for number, name in enumerate(
        ["mode", "speaker", "skip", "reverse", "flags", "headphones", "led"], start=2
    ):
        required(reply, number, name, field.TYPE_INT32)

    telemetry.field.add(
        number=2,
        name="trace",
        type=field.TYPE_MESSAGE,
        type_name=".Trace",
        label=field.LABEL_OPTIONAL,
    )
    telemetry.field.add(
        number=3,
        name="action",
        type=field.TYPE_MESSAGE,
        type_name=".Action",
        label=field.LABEL_OPTIONAL,
    )
    required(trace, 1, "ticks", field.TYPE_FIXED64)
    for number, name in enumerate(["sequence", "source", "category", "code"], start=2):
        required(trace, number, name, field.TYPE_UINT32)
    required(trace, 6, "payload", field.TYPE_BYTES)
    required(action, 1, "timestamp", field.TYPE_FIXED32)
    required(action, 2, "code", field.TYPE_UINT32)

    pool = descriptor_pool.DescriptorPool()
    pool.Add(schema)

    def cls(name: str) -> Any:
        return message_factory.GetMessageClass(pool.FindMessageTypeByName(name))

    return cls("Inventory"), cls("Reply"), cls("Telemetry")


_Inventory, _Reply, _Telemetry = _messages()


def _decode(cls: Any, payload: bytes) -> Any:
    try:
        message = cls.FromString(payload)
    except DecodeError as error:
        raise ValueError("Malformed protobuf") from error
    if not message.IsInitialized():
        raise ValueError("Incomplete protobuf")
    return message


@dataclass(frozen=True)
class BoxSettings:
    """Volume limits are quarter steps, from 0 (25%) to 3 (100%)."""

    speaker: int = 0
    headphones: int = 0
    skip: bool = True
    reverse: bool = False
    led: int = 0
    field2: int = 7
    field6: int = 1

    def __post_init__(self) -> None:
        if self.speaker not in range(4) or self.headphones not in range(4):
            raise ValueError("Volume limit out of range")
        if any(not 0 <= value < 2**32 for value in (self.field2, self.field6)):
            raise ValueError("Expert fields must fit 32 bits")
        if self.led not in range(3):
            raise ValueError("LED setting out of range")


def inventory_items(payload: bytes) -> dict[str, int]:
    return {
        UID.from_int(item.uid).ruid: item.audio_id for item in _decode(_Inventory, payload).entries
    }


def inventory_payload(entries: dict[str, int]) -> bytes:
    """Rebuild the request and discard unknown fields and caller-supplied metadata."""
    query = _Inventory()
    for ruid, audio_id in entries.items():
        query.entries.add(uid=UID.from_ruid(ruid).value, audio_id=audio_id)
    return query.SerializeToString()


def settings_from_reply(payload: bytes) -> BoxSettings:
    """Map signed proto2 fields to the unsigned expert controls of the admin API."""
    reply = _decode(_Reply, payload)
    if reply.skip not in (0, 1) or reply.reverse not in (0, 1):
        raise ValueError("Invalid gesture configuration")
    return BoxSettings(
        speaker=reply.speaker,
        headphones=reply.headphones,
        led=reply.led,
        skip=bool(reply.skip),
        reverse=bool(reply.reverse),
        field2=reply.mode & 0xFFFFFFFF,
        field6=reply.flags & 0xFFFFFFFF,
    )


def _signed(value: int) -> int:
    return value if value < 2**31 else value - 2**32


def marked_items(payload: bytes) -> set[str]:
    return {UID.from_int(uid).ruid for uid in _decode(_Reply, payload).stale}


def freshness(
    payload: bytes,
    assignments: dict[str, int],
    settings: BoxSettings,
    external: frozenset[str] = frozenset(),
    live: frozenset[str] = frozenset(),
    requested: frozenset[str] = frozenset(),
) -> tuple[bytes, int]:
    """Flag changed local assignments. Never invalidate an unknown cached title."""
    inventory = _decode(_Inventory, payload)
    reply = _Reply(
        mode=_signed(settings.field2),
        flags=_signed(settings.field6),
        speaker=settings.speaker,
        headphones=settings.headphones,
        skip=int(settings.skip),
        reverse=int(settings.reverse),
        led=settings.led,
    )
    # Leave space for larger int32 varints in the 305-byte CC3200 response.
    maximum = min(32, (305 - reply.ByteSize()) // 9)
    seen: set[int] = set()
    # Reserve room for explicit one-shot requests even in a long Live inventory.
    # Only mark titles that the speaker itself reported.
    if requested:
        for entry in inventory.entries:
            if entry.uid not in seen and UID.from_int(entry.uid).ruid in requested:
                reply.stale.append(entry.uid)
                seen.add(entry.uid)
                if len(seen) == maximum:
                    return reply.SerializeToString(), len(seen)
    for entry in inventory.entries:
        key = UID.from_int(entry.uid).ruid
        audio_id = assignments.get(key)
        if (
            audio_id is not None
            and (audio_id != entry.audio_id or key in live)
            and entry.uid not in seen
        ):
            reply.stale.append(entry.uid)
            seen.add(entry.uid)
            if len(seen) == maximum:
                break
    if external:
        # Keep local settings and marks ahead of any upstream suggestions.
        for item in inventory.entries:
            if len(seen) == maximum:
                break
            key = UID.from_int(item.uid).ruid
            if key in external and key not in assignments and item.uid not in seen:
                reply.stale.append(item.uid)
                seen.add(item.uid)
    return reply.SerializeToString(), len(seen)


@dataclass(frozen=True)
class Event:
    kind: str
    ruid: str | None = None
    detail: str | None = None


_TAGS = {8627: "tag.valid", 8630: "tag.removed", 8646: "tag.invalid"}
_ACTIONS = {
    1: "ear.up",
    2: "ear.down",
    3: "knock.forward",
    4: "knock.backward",
    5: "tilt.forward",
    6: "tilt.backward",
    7: "charger.on",
    8: "charger.off",
    11: "playback.starting",
    12: "playback.started",
    13: "playback.stopped",
}


def decode_rtnl(payload: bytes) -> list[Event]:
    """Decode one unframed RPC. Drop all unrecognized telemetry, including raw logs."""
    rpc = _decode(_Telemetry, payload)
    events = []
    if rpc.HasField("trace"):
        log = rpc.trace
        data = log.payload
        if log.category == 15 and log.code in _TAGS and len(data) >= 8:
            events.append(Event(_TAGS[log.code], UID.from_rtnl(data[:8]).ruid))
        elif (log.category, log.code) in {(20, 6803), (22, 297)} and len(data) >= 4:
            events.append(
                Event("playback.audio_id", detail=str(int.from_bytes(data[:4], "little")))
            )
        elif (log.category, log.code) == (27, 8672) and len(data) >= 12:
            level = int.from_bytes(data[8:12], "little", signed=True)
            events.append(Event("volume.changed", detail=str(level)))
    if rpc.HasField("action") and rpc.action.code in _ACTIONS:
        events.append(Event(_ACTIONS[rpc.action.code]))
    return events
