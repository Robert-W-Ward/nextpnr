"""e50f LAB/MLAB clock-inversion column reader and editor.

This module provides two pure-Python functions for uncompressed e50f
configuration columns that contain the clock polarity fields of an interior
LAB or MLAB tile:

``read_edges(frame, y)``
    Validate a 524-byte column and return the three inversion bits
    ``[CLK0, CLK1, CLK2]`` in physical line order.  ``0`` selects the rising
    clock edge and ``1`` selects the falling clock edge.

``set_edge(frame, y, line, value)``
    Return a new 524-byte column with the selected inversion bit changed.
    Unrelated payload bytes are preserved and both check words are repaired.

The frame layout and bit address are:

* 524-byte column: bytes 0..515 payload, 516..519 EDCRC, 520..521 reserved
  framing, 522..523 CRC16.
* Payload bit index for tile row ``y`` and clock line ``line``::

      row = 86 * y + 2 + (44, 43, 41)[line]
      bank, word = divmod(row - 24, 122)
      bit = 224 + 32 * word + 31 - bank

* ``y`` is the tile Y coordinate, 1..40 inclusive.  This tool deliberately
  cannot identify the column type; callers must exclude PRAM and edge columns. It performs
  no bitstream assembly, compression, device programming, or routing.

Integrity is verified with both the frame CRC16 (all 524 bytes, initial
0xffff, polynomial 0xa001 reflected, residual zero) and the 32-bit EDCRC over
the 122 little-endian words in payload bytes 28..515 (polynomial 0xf4acfb13,
initial value 1).  Invalid lengths, bytes, checksums, row numbers, clock line
numbers, or values raise ``ValueError``.  No files, subprocesses, or network
resources are accessed by this module.

Assumptions and limitations: the caller supplies the correct uncompressed
e50f inversion column for an interior LAB or MLAB; PLD/ORAM framing and tile
placement are outside this module.  The mapping is for the 5CEBA4F23C7 e50f
column geometry only and makes no claim about other families or about the
functional behavior of clock-enable, reset, or clock-source fields.

Geometry and field mapping credit: Olivier Galibert's Mistral (BSD-3-Clause;
DeanoC fork), e50f column layout (cvd-e50f.cc,
cv-files.cc) and the Cyclone V lab's independent e50f field measurements
(docs/findings/lab-clock-inversion.md in the lab repository). The clock-line polarity
addresses are 86*y + 46 (CLK0), 86*y + 45 (CLK1), and 86*y + 43 (CLK2).

ISC License

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY
SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION
OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN
CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
"""

FRAME_SIZE = 524
PAYLOAD_SIZE = 516
EDCRC_OFFSET = 516
CRC_OFFSET = 522
Y_MIN = 1
Y_MAX = 40
_LINE_OFFSETS = (44, 43, 41)
_EDCRC_POLY = 0xF4ACFB13


def _make_crc_table():
    table = []
    for value in range(256):
        crc = value
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
        table.append(crc)
    return tuple(table)


_CRC_TABLE = _make_crc_table()


def _crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ byte) & 0xFF]
    return crc


def _edcrc(payload):
    words = [int.from_bytes(payload[i:i + 4], "little")
             for i in range(28, PAYLOAD_SIZE, 4)]
    state = 1
    for shift in range(31, -1, -1):
        for word in words:
            feedback = ((state >> 31) ^ (word >> shift)) & 1
            state = ((state << 1) & 0xFFFFFFFF) ^ (
                _EDCRC_POLY if feedback else 0)
    return state.to_bytes(4, "little")


def _check_y(y):
    if not isinstance(y, int) or isinstance(y, bool) or not Y_MIN <= y <= Y_MAX:
        raise ValueError(f"tile Y must be an integer in {Y_MIN}..{Y_MAX}")


def _check_line(line):
    if (not isinstance(line, int) or isinstance(line, bool)
            or line not in (0, 1, 2)):
        raise ValueError("clock line must be 0, 1, or 2")


def _check_value(value):
    if not isinstance(value, int) or isinstance(value, bool) or value not in (0, 1):
        raise ValueError("edge value must be 0 or 1")


def _validated(frame):
    if not isinstance(frame, (bytes, bytearray, memoryview)):
        raise ValueError("frame must be a 524-byte bytes-like object")
    data = bytes(frame)
    if len(data) != FRAME_SIZE:
        raise ValueError(f"frame must be exactly {FRAME_SIZE} bytes")
    if _crc16(data) != 0:
        raise ValueError("invalid frame CRC16")
    if data[EDCRC_OFFSET:EDCRC_OFFSET + 4] != _edcrc(data[:PAYLOAD_SIZE]):
        raise ValueError("invalid frame EDCRC")
    return data


def _bit_index(y, line):
    row = 86 * y + 2 + _LINE_OFFSETS[line]
    bank, word = divmod(row - 24, 122)
    return 224 + 32 * word + 31 - bank


def read_edges(frame, y):
    """Return ``[CLK0, CLK1, CLK2]`` inversion bits (0 rising, 1 falling).

    ``frame`` must be a valid 524-byte uncompressed e50f inversion column and
    ``y`` the tile Y coordinate (1..40).  Raises ``ValueError`` on malformed
    data, a bad checksum, or an out-of-range row.
    """
    data = _validated(frame)
    _check_y(y)
    return [((data[_bit_index(y, line) // 8] >>
              (_bit_index(y, line) % 8)) & 1) for line in range(3)]


def set_edge(frame, y, line, value):
    """Return a new 524-byte column with one clock inversion bit set.

    ``line`` selects CLK0, CLK1, or CLK2 (0..2); ``value`` is 0 for rising or
    1 for falling.  The input frame is validated before any edit, unrelated
    bytes are preserved, and both the EDCRC and CRC16 check words are repaired.
    Raises ``ValueError`` for invalid frame data, row, line, or value.
    """
    data = _validated(frame)
    _check_y(y)
    _check_line(line)
    _check_value(value)
    bit = _bit_index(y, line)
    payload = bytearray(data[:PAYLOAD_SIZE])
    byte_index, bit_index = divmod(bit, 8)
    if value:
        payload[byte_index] |= 1 << bit_index
    else:
        payload[byte_index] &= ~(1 << bit_index)
    result = bytearray(data)
    result[:PAYLOAD_SIZE] = payload
    result[EDCRC_OFFSET:EDCRC_OFFSET + 4] = _edcrc(payload)
    result[CRC_OFFSET:CRC_OFFSET + 2] = _crc16(result[:CRC_OFFSET]).to_bytes(2, "little")
    return bytes(result)
