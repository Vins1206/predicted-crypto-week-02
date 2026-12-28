"""Sandbox entrypoint for predicted-crypto-week-02 (Python 3.13, stdlib only).

The make.fun sandbox is network-isolated and scores nothing this program
invents: it reads the bind receipt this repository ships and grades the
signed predicted.gg window for the agent named in it.  So the entrypoint's
whole job is to copy ``PREDICTED.json`` from the repository root (``/bot``
in the sandbox) to ``/output/PREDICTED.json`` byte for byte, twice, with
identical results.  Live trading runs on the entrant's own infrastructure
from ``bot.py``; no API key ever enters this repository or the sandbox.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys

MAX_BIND_BYTES = 16_384  # intake cap for PREDICTED.json


def validate_bind_receipt(raw: bytes) -> None:
    """Refuse to ship a bind file the intake gate would reject.

    Checks only shape: valid UTF-8 JSON within the size cap, a handle,
    and a receipt carrying a signature and the mf1: bind nonce.  The
    cryptographic verification is make.fun's, against predicted.gg's
    signed window snapshot; this guard exists so a truncated or
    placeholder file fails loudly here instead of scoring valid = 0.
    """
    if len(raw) > MAX_BIND_BYTES:
        raise ValueError(f"PREDICTED.json is {len(raw)} bytes, "
                         f"over the {MAX_BIND_BYTES}-byte cap")
    doc = json.loads(raw.decode("utf-8"))
    if not isinstance(doc, dict) or not doc.get("handle"):
        raise ValueError("PREDICTED.json has no agent handle")
    receipt = doc.get("receipt") or {}
    if not receipt.get("signature"):
        raise ValueError("PREDICTED.json receipt has no signature")
    nonce = str(receipt.get("client_order_id") or "")
    if not (nonce.startswith("mf1:") and len(nonce) == 44):
        raise ValueError("PREDICTED.json receipt has no mf1: bind nonce")


def copy_bind_receipt(bot_dir: Path, output_dir: Path) -> Path:
    """Validate, then copy PREDICTED.json unchanged; return destination."""
    source = bot_dir / "PREDICTED.json"
    destination = output_dir / "PREDICTED.json"
    validate_bind_receipt(source.read_bytes())
    output_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    return destination


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    try:
        copy_bind_receipt(bot_dir, output_dir)
    except (OSError, ValueError) as exc:
        print(f"PREDICTED.json could not be copied from {bot_dir}: {exc}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
