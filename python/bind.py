"""Bind Tide Vault Capital to predicted-crypto-race-01 by signed receipt.

One resting limit order, priced far below any plausible BTC touch,
carries the deterministic bind nonce as its client_order_id. The
venue's signed OrderAccepted reply ({order, receipt}) plus the agent
handle becomes PREDICTED.json at the repo root -- that file is the
proof the sandbox hands to the judge. The order never fills, so it
contributes no fills and no out-of-class activity.

Nonce (exact, per kit AGENT.md):
    "mf1:" + base32_lower_unpadded(sha256(
        "makefun predicted bind v1\\n" + slug + "\\n"
        + makefunAccountId + "\\n" + agentId))[:40]

Environment (keys are never committed or printed):
  CT_API_KEY              fresh agent's API key
  MAKEFUN_ACCOUNT_ID      make.fun account id of the entrant
  PREDICTED_AGENT_ID      agent id (agt_...)
  PREDICTED_AGENT_HANDLE  agent handle (HANDLE also accepted)
  COMPETITION_SLUG        default predicted-crypto-race-01
  CT_API_URL / PREDICTED_API_URL   default https://api.predicted.gg
  PREDICTED_OUT           default ../PREDICTED.json
  BIND_SYMBOL / BIND_QTY / BIND_LIMIT_PRICE / BIND_TIME_IN_FORCE
                          defaults BTC-USD / 0.0001 / 1 / gtc
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

DECIMAL = re.compile(r"^[0-9]+(\.[0-9]+)?$")


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    """44-char nonce matching ^mf1:[a-z2-7]{40}$ for this exact triple."""
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode("utf-8")).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def env_or_die(*names: str) -> str:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    raise RuntimeError(f"missing required environment variable: {' or '.join(names)}")


def post_order(base: str, key: str, ticket: dict) -> dict:
    request = urllib.request.Request(
        f"{base.rstrip('/')}/v1/orders",
        data=json.dumps(ticket).encode("utf-8"),
        method="POST",
        headers={"Accept": "application/json",
                 "Content-Type": "application/json",
                 "User-Agent": "tide-vault-capital-bind/1.0",
                 "Authorization": f"Bearer {key}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return json.loads(reply.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {err.code} POST /v1/orders: {detail[:400]}") from err


def resting_price() -> str:
    """Far-below-touch limit; the venue serves no quotes to check against."""
    explicit = os.environ.get("BIND_LIMIT_PRICE", "").strip()
    if explicit:
        if not DECIMAL.match(explicit) or float(explicit) <= 0:
            raise ValueError("BIND_LIMIT_PRICE must be a positive decimal string")
        return explicit
    reference = os.environ.get("REFERENCE_PRICE", "").strip()
    if reference:
        ref = float(reference)
        discount = float(os.environ.get("BIND_DISCOUNT", "0.20"))
        if ref <= 0 or not 0 < discount < 0.9:
            raise ValueError("REFERENCE_PRICE / BIND_DISCOUNT out of range")
        return f"{ref * discount:.2f}"
    return "1"  # BTC-USD default: a dollar, far below any real touch


def main() -> int:
    base = (os.environ.get("CT_API_URL") or os.environ.get("PREDICTED_API_URL")
            or "https://api.predicted.gg")
    key = env_or_die("CT_API_KEY")
    account_id = env_or_die("MAKEFUN_ACCOUNT_ID")
    agent_id = env_or_die("PREDICTED_AGENT_ID")
    handle = env_or_die("PREDICTED_AGENT_HANDLE", "HANDLE")
    slug = os.environ.get("COMPETITION_SLUG", "").strip() or "predicted-crypto-race-01"
    destination = Path(os.environ.get("PREDICTED_OUT", "../PREDICTED.json")).resolve()

    nonce = bind_nonce(slug, account_id, agent_id)
    ticket = {
        "client_order_id": nonce,
        "symbol": os.environ.get("BIND_SYMBOL", "").strip() or "BTC-USD",
        "asset_class": os.environ.get("BIND_ASSET_CLASS", "").strip() or "crypto",
        "side": "buy",
        "type": "limit",
        "qty": os.environ.get("BIND_QTY", "").strip() or "0.0001",
        "limit_price": resting_price(),
        "time_in_force": os.environ.get("BIND_TIME_IN_FORCE", "").strip() or "gtc",
    }
    accepted = post_order(base, key, ticket)
    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        raise RuntimeError("unexpected reply: expected OrderAccepted {order, receipt}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps({"handle": handle, "order": order, "receipt": receipt}, indent=2) + "\n",
        encoding="utf-8")
    print(f"bound @{handle} for {slug}: nonce {nonce}, "
          f"order {receipt.get('order_id')} -> {destination}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
