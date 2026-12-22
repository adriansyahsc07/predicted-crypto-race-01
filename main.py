"""Tide Vault Capital -- sandbox handoff for predicted-crypto-race-01.

make.fun grades this entry in an offline, secret-free sandbox
(program/v1, Python 3.13, standard library only). Nothing trades here:
the program simply delivers the bind receipt, PREDICTED.json, from the
repository root into the output directory so the judge can verify the
predicted.gg agent behind the entry. The live bot is python/main.py and
runs on the entrant's own machine for the whole race window.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def receipt_paths() -> tuple[Path, Path]:
    """Resolve (source, destination) honouring the harness env overrides."""
    root = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    outbox = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    return root / "PREDICTED.json", outbox / "PREDICTED.json"


def deliver() -> int:
    source, destination = receipt_paths()
    if not source.is_file():
        print(f"bind receipt not found at {source}", file=sys.stderr)
        return 1
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Copy directly, never via a scratch file inside the output folder:
    # the harness invokes this twice and expects identical bytes.
    shutil.copyfile(source, destination)
    if destination.stat().st_size != source.stat().st_size:
        print("copied receipt has a different size than the source", file=sys.stderr)
        return 1
    print(f"receipt delivered: {destination} ({source.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(deliver())
