"""Opens the encrypted alert pictures of Imou cameras (DHAV packet, AES).

The format is not documented by Imou. Only pictures of the owner's cameras can
be opened: the key comes from the serial number or the picture password that
the imou_life integration obtains with the owner's credentials.
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

try:  # recent versions keep OFB among the "decrepit" algorithms
    from cryptography.hazmat.decrepit.ciphers.modes import OFB
except ImportError:
    OFB = modes.OFB

# Length of the fields of the extended header; those not listed take 4 bytes
_EIGHT = {
    *(0x82, 0x84, 0x88, 0x8A, 0x90, 0x91, 0x92, 0x93),
    *(0x95, 0x97, 0x99, 0x9A, 0x9B, 0x9C, 0xB0, 0xB3),
}


class UnreadablePicture(Exception):
    """The format is unknown or the key is wrong."""


def _md5(text: str) -> str:
    return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()


def _field(data: bytes, kind: int, end: int) -> int | None:
    """Return the position of a field of the extended header."""
    i = 24
    while i < end:
        if data[i] == kind:
            return i
        if data[i] == 0xB5:
            i += max(data[i + 1], 4)
        else:
            i += 8 if data[i] in _EIGHT else 4
    return None


def open_picture(data: bytes, serial: str, password: str | None = None) -> bytes:
    """Return the JPEG contained in the packet."""
    if data[:2] == b"\xff\xd8":
        return data  # not encrypted
    if len(data) < 32 or data[:4] != b"DHAV" or data[-8:-4] != b"dhav":
        raise UnreadablePicture("unknown or incomplete packet")
    start = 24 + data[22]
    if len(data) < start + 8:
        raise UnreadablePicture("incomplete packet")
    body = data[start:-8]

    if (i := _field(data, 0xB5, start)) is not None:
        clear = int.from_bytes(data[i + 3 : i + 6], "little")
        hidden = int.from_bytes(data[i + 6 : i + 9], "little")
        vector = data[i + 27 : min(i + 43, start)]
        if len(vector) != 16:
            raise UnreadablePicture("incomplete header")
        secrets = [item for item in (password, serial) if item]

        def decrypt(block: bytes, secret: str) -> bytes:
            base = _md5(f"admin:Login to {serial}:{secret}").upper()
            key = hashlib.pbkdf2_hmac(
                "sha256", base.encode(), serial.encode(), 20000, 32
            )
            return Cipher(algorithms.AES(key), OFB(vector)).decryptor().update(block)

    elif (i := _field(data, 0x95, start)) is not None:
        clear = int.from_bytes(data[i + 2 : i + 4], "little")
        hidden = -(-int.from_bytes(data[i + 4 : i + 8], "little") // 16) * 16
        secrets = [_md5(serial)]

        def decrypt(block: bytes, secret: str) -> bytes:
            key = base64.b64encode(_md5(f"HS:{secret}")[:12].encode())
            return Cipher(algorithms.AES(key), modes.ECB()).decryptor().update(block)

    else:
        secrets, clear, hidden = [""], len(body), 0

        def decrypt(block: bytes, secret: str) -> bytes:
            return block

    for secret in secrets:
        picture = (
            body[:clear]
            + decrypt(body[clear : clear + hidden], secret)
            + body[clear + hidden :]
        )
        if picture[:2] == b"\xff\xd8":
            return picture
    raise UnreadablePicture("wrong key")
