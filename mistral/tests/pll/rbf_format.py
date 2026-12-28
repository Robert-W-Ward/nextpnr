#!/usr/bin/env python3
"""Check former OPT_B, compression and encoded length directly in the RBF ORAM."""
import argparse
from pathlib import Path

# Former .bt option value on the PLL fixtures: 3.9..3.39 then 4.0..4.32,
# least-significant bit first.
FORMER_OPT_B = 0xffffff402dffffff

# The 5CSEBA6U23I7 used by the PLL tests is an SX120F (size_adjust 2853).
# SX50F uses 2855; raw/uncompressed RBFs subtract 2437 on both dies.
SIZE_ADJUST = {"sx120f": 2853, "sx50f": 2855}
RAW_SIZE_ADJUST = 2437

OPT_B_LOW = (3, 9, 31)
OPT_B_HIGH = (4, 0, 33)
COMPRESSION_DIS = (6, 35, 1)
LENGTH_LOW = (5, 15, 25)
LENGTH_HIGH = (4, 0, 7)


def field(data, strip, offset, count):
    """Read a little-endian bit field from an ORAM strip of the RBF header."""
    assert 0 <= strip < 32 and offset >= 0 and count >= 0 and offset + count <= 40
    base = 132 + (strip >> 3)
    bit = 7 - (strip & 7)
    return sum(((data[base + 4 * (offset + i)] >> bit) & 1) << i for i in range(count))


def crc16(data):
    state = 0xffff
    for byte in data:
        state ^= byte
        for _ in range(8):
            state = (state >> 1) ^ (0xa001 if state & 1 else 0)
    return state


def verify_rbf(data, compressed=True, model="sx120f"):
    """Require exact former OPT_B, expected compression flag and encoded length."""
    data = bytes(data)
    if not __debug__:
        raise RuntimeError("assertions required")
    assert len(data) >= 296, "truncated RBF ORAM header"
    opt_b = field(data, *OPT_B_LOW) | (field(data, *OPT_B_HIGH) << 31)
    expected = FORMER_OPT_B if compressed else 0xffffff40adffffff
    assert opt_b == expected, f"OPT_B {opt_b:016x} != {expected:016x}"
    flag = field(data, *COMPRESSION_DIS)
    expected_flag = int(not compressed)
    assert flag == expected_flag, f"compression flag {flag} != {expected_flag}"
    length = field(data, *LENGTH_LOW) | (field(data, *LENGTH_HIGH) << 25)
    adjust = SIZE_ADJUST[model] if compressed else RAW_SIZE_ADJUST
    expected_length = len(data) * 8 - adjust
    assert length == expected_length, f"encoded length {length} != {expected_length}"
    assert crc16(data[132:294]) == int.from_bytes(data[294:296], "little"), "ORAM CRC16"
    return opt_b, flag, length


def reject_mutations(data, compressed=True, model="sx120f"):
    """Assert every bit in the required fields is rejected when flipped."""
    verify_rbf(data, compressed, model)
    for strip, offset, count in (OPT_B_LOW, OPT_B_HIGH, COMPRESSION_DIS, LENGTH_LOW):
        for i in range(count):
            bad = bytearray(data)
            bad[132 + (strip >> 3) + 4 * (offset + i)] ^= 0x80 >> (strip & 7)
            # A valid CRC must not hide an incorrect field.
            bad[294:296] = crc16(bad[132:294]).to_bytes(2, "little")
            try:
                verify_rbf(bad, compressed, model)
            except AssertionError:
                continue
            raise AssertionError(f"accepted mutation at strip {strip} bit {offset + i}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rbf", type=Path)
    parser.add_argument("--model", choices=sorted(SIZE_ADJUST), default="sx120f")
    parser.add_argument("--uncompressed", action="store_true")
    parser.add_argument("--mutations", action="store_true",
                        help="also require every protected bit flip to be rejected")
    args = parser.parse_args()
    data = args.rbf.read_bytes()
    result = verify_rbf(data, not args.uncompressed, args.model)
    if args.mutations:
        reject_mutations(data, not args.uncompressed, args.model)
    print("PASS: OPT_B %016x compression_dis %d encoded length %d" % result)


if __name__ == "__main__":
    main()
