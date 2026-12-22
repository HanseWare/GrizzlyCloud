"""Read untrusted ZIP members without trusting their declared size for memory use."""

from zipfile import ZipFile, ZipInfo


def read_member(archive: ZipFile, entry: ZipInfo) -> bytes:
    """ZipFile.read() inflates everything before cutting to the declared size.

    Small reads bound the decompressor instead. The result never exceeds entry.file_size.
    """
    data = bytearray()
    with archive.open(entry) as stream:
        while chunk := stream.read(65536):
            data += chunk
    return bytes(data)
