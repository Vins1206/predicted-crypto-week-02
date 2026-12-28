"""Bind-by-receipt helper for predicted-crypto-week-02 (stdlib + curl).

Computes the deterministic bind nonce

    mf1: + first 40 chars of lowercase unpadded base32(
        sha256("makefun predicted bind v1\\n<slug>\\n<account>\\n<agent>"))

places one far-below-touch resting limit buy on BTC-USD (qty 0.0001 at
a $1 limit: it can never fill, so it adds no fill and no out-of-class
risk), and writes ``{"handle", "order", "receipt"}`` to PREDICTED.json
at the repository root.  Resting mf1: bind orders are excluded from the
venue's accepted-order count, so the bind does not dilute the tagged
race-order ratio.

Environment (never commit a key):
  CT_API_KEY             predicted.gg agent API key
  MAKEFUN_ACCOUNT_ID     make.fun account id the nonce binds to
  PREDICTED_AGENT_ID     fresh agent id (agt_...)
  PREDICTED_AGENT_HANDLE agent handle
  PREDICTED_OUT          output path (default ./PREDICTED.json)
  PREDICTED_API_URL      default https://api.predicted.gg
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SLUG = "predicted-crypto-week-02"
NONCE_RE = re.compile(r"^mf1:[a-z2-7]{40}$")


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = (f"makefun predicted bind v1\n{slug}\n"
                f"{account_id}\n{agent_id}").encode("utf-8")
    encoded = base64.b32encode(hashlib.sha256(preimage).digest())
    return "mf1:" + encoded.decode("ascii").rstrip("=").lower()[:40]


def required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"missing environment variable {name}")
    return value


def main() -> int:
    api_key = required("CT_API_KEY")
    account_id = required("MAKEFUN_ACCOUNT_ID")
    agent_id = required("PREDICTED_AGENT_ID")
    handle = required("PREDICTED_AGENT_HANDLE")
    base = os.environ.get("PREDICTED_API_URL",
                          "https://api.predicted.gg").rstrip("/")
    out = Path(os.environ.get("PREDICTED_OUT", "PREDICTED.json"))

    nonce = bind_nonce(SLUG, account_id, agent_id)
    assert NONCE_RE.match(nonce), nonce
    payload = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    proc = subprocess.run(
        ["curl", "-sS", "-X", "POST", "-A", "cedarline-crypto-momentum/1.0",
         "-H", "Accept: application/json",
         "-H", "Content-Type: application/json",
         "-H", f"Authorization: Bearer {api_key}",
         "--data-binary", json.dumps(payload),
         "-w", "\n%{http_code}", "--max-time", "30",
         f"{base}/v1/orders"],
        capture_output=True, text=True, timeout=40)
    if proc.returncode != 0:
        print(f"curl failed: {proc.stderr.strip()[:300]}", file=sys.stderr)
        return 1
    body, _, code = proc.stdout.rpartition("\n")
    if int(code.strip() or "0") >= 400:
        print(f"bind order refused HTTP {code.strip()}: {body[:300]}",
              file=sys.stderr)
        return 1
    accepted = json.loads(body)
    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        print("unexpected response: expected {order, receipt}",
              file=sys.stderr)
        return 1
    out.write_text(json.dumps(
        {"handle": handle, "order": order, "receipt": receipt},
        indent=2) + "\n", encoding="utf-8")
    print(f"bind receipt for @{handle} nonce {nonce} "
          f"order {receipt.get('order_id')} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
