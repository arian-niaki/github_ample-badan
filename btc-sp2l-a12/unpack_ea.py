#!/usr/bin/env python3
"""Rebuild the MT5 .mq5 files from the compressed GitHub parts.

The repository stores each 36 KB Expert Advisor as two small compressed parts
(`NAME.mq5.xz.b64.p1`, `.p2`) so every file can be pushed in small commits.
Run this once in the btc-sp2l-a12 folder:

    python unpack_ea.py

It writes `BTCUSD_A12.mq5` and `a12_original/BTCUSD_A12_original.mq5` with the
exact original bytes (checked by SHA-256 below).

SHA-256 (printed after unpacking):
  BTCUSD_A12.mq5                 2c6b48983709a414c8cc7e8f171193e45e696cf9133d7e29cd24c6a9f0fb00c8
  BTCUSD_A12_original.mq5        42f11eb32fb87b48862e719ab9fbc6d73d84ebd5082ea636e7deb2c52d770d8f
"""
from __future__ import annotations

import base64
import hashlib
import lzma
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGETS = ["BTCUSD_A12.mq5", "a12_original/BTCUSD_A12_original.mq5"]


def main() -> None:
    for rel in TARGETS:
        p = HERE / rel
        parts = sorted(p.parent.glob(p.name + ".xz.b64.p*"))
        if not parts:
            print(f"skip {rel}: no parts")
            continue
        raw = lzma.decompress(base64.b64decode("".join(x.read_text() for x in parts)))
        p.write_bytes(raw)
        print(f"wrote {rel}: {len(raw)} bytes  sha256 {hashlib.sha256(raw).hexdigest()}")


if __name__ == "__main__":
    main()
