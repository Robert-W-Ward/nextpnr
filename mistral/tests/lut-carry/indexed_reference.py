"""Exact SX120F decodes after the 6202842/6941e25 route-index fixes."""
import collections
import gzip
import subprocess
import sys
import tempfile
from pathlib import Path

import reference

# Captured independently with Robert-W-Ward/mistral f4d07ea, before the
# DeanoC merge. The original Quartus payloads and receipts stay immutable.
DIGESTS = {
    "lab-carry": "ccd60815a104999712d6a6079eba6dbcad9875b2fe0ebeea88ec2d0945174b14",
    "lab-l5": "d588d7bc20a9297aa70410e391982b87326ed11be141cd0ae3c9672e136dc744",
    "lab-l6-bottom": "6a9e03679c1276f33445680a7ed43ad2449b702448fdaf56ed76dbe9af0ed8b9",
    "lab-l6-top": "92eea79ac7c9eb3f91e3b4ef54b66f95b4e250021013dc9ba0fee0952245a2c5",
    "mlab-carry": "28f0f2ffdd4d9d1ba538d2f717b2a2f1342434c6383ca7d319641cd6846128eb",
    "mlab-l5": "f6af87594ac04bab476a4780959ac341860e4a65256379e1551787797c67ebbc",
    "mlab-l6-bottom": "dfa8f0397f0221ad109e52f4c78e38f37ea35433f4a239196d408bb12a850598",
    "mlab-l6-top": "fb814a9be02e636344bb2045a27b6d33c5f0dcf6a975d1fb5aaec0722f94f701",
}


# DeanoC ca4a9f8 has the route fix but still emits the raw OPT_B field.
RAW_DIGESTS = {
    "lab-carry": "720f7a217f571c12f77b70a0bcb91795e79d468f347e29fe2d9392b38ef62e53",
    "lab-l5": "9d29ff309b9bc2016c23de318271533fd1040c6d94fced7628f7ba97b960027f",
    "lab-l6-bottom": "3743dd362ae8a1c1d1246df78bd0c341fe508ca4c3f906ca57de94f6aabdbe92",
    "lab-l6-top": "874a54c8f7296cc682c597710b5748761a4b11d25d3d3673839314515eea5f3f",
    "mlab-carry": "9b803bace74158c90837ad60a3dc8d6ca7f5f1dc97b49101e8a6d94b83bc13f9",
    "mlab-l5": "b5c1829b54fec168173781052fbd13bf294273d6ba3c2e1108e0500959566ec8",
    "mlab-l6-bottom": "bcbde9f0a28f42e81f0936bdb414d153092023b7f6884c7f0bdc956b68d337ec",
    "mlab-l6-top": "6975cf66f738c12d38592212b1a4c03b8a242c266ba4c489af1140374693b4fa",
}


def main(decoder, mode):
    if not __debug__:
        raise SystemExit("assertions required")
    values = reference.load(reference.ROOT, None)
    digests = {"raw": RAW_DIGESTS, "derived": DIGESTS}[mode]
    assert set(reference.CASES) == digests.keys()
    for case, digest in digests.items():
        src = reference.ROOT / "fixtures" / case
        old = collections.Counter(reference.text(src, "fitted.bt").splitlines())
        with tempfile.TemporaryDirectory() as tmp:
            rbf, bt, rebuilt = [Path(tmp) / name for name in ("fit.rbf", "fit.bt", "rebuilt.rbf")]
            rbf.write_bytes(gzip.decompress((src / "fitted.rbf.gz").read_bytes()))
            subprocess.run([decoder, "decomp", "5CSEBA6U23I7", rbf, bt], check=True)
            assert reference.sha(bt.read_bytes()) == digest, case
            new = collections.Counter(bt.read_text().splitlines())
            sink = "015.019.0007" if case.startswith("mlab-") else "033.059.0022"
            assert old - new == ({} if mode == "raw" else {"o OPT_B ffffff40.adffffff": 1})
            assert new - old == {f"r CMUXVG.042.000.2:CLKOUT SCLK.{sink}": 1}
            subprocess.run([decoder, "comp", bt, rebuilt], check=True)
            assert rebuilt.read_bytes() == rbf.read_bytes(), case
    print(f"{len(DIGESTS)} exact decodes and rebuilds, {len(values)} four-corner arcs")


if __name__ == "__main__":
    main(*sys.argv[1:])
