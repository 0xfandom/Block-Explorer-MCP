"""
Tenderly API Client
Handles transaction tracing via Tenderly (free public endpoint or authenticated).

Endpoints used:
  Public (no key):  GET https://api.tenderly.co/api/v1/public-contract/{chain_id}/trace/{tx_hash}
  Authenticated:    GET https://api.tenderly.co/api/v1/account/{account}/project/{project}/trace/{tx_hash}
                    Header: X-Access-Key: {api_key}

Common chain IDs:
  1        — Ethereum Mainnet
  42161    — Arbitrum One
  421614   — Arbitrum Sepolia (testnet)
  10       — Optimism
  137      — Polygon
  8453     — Base
  11155111 — Ethereum Sepolia (testnet)

Set these optional env vars for authenticated access (higher rate limits):
  TENDERLY_API_KEY
  TENDERLY_ACCOUNT
  TENDERLY_PROJECT
"""

import httpx
import os

# Human-readable names for common chains
CHAIN_NAMES: dict[int, str] = {
    1:        "Ethereum Mainnet",
    42161:    "Arbitrum One",
    421614:   "Arbitrum Sepolia",
    421613:   "Arbitrum Goerli",
    10:       "Optimism",
    137:      "Polygon",
    8453:     "Base",
    11155111: "Ethereum Sepolia",
    5:        "Ethereum Goerli",
}


def _get_trace_url(tx_hash: str, chain_id: int = 1) -> tuple[str, dict]:
    """
    Returns (url, headers) — uses authenticated endpoint if env vars are set,
    otherwise falls back to the free public endpoint.
    """
    api_key = os.getenv("TENDERLY_API_KEY", "").strip()
    account = os.getenv("TENDERLY_ACCOUNT", "").strip()
    project = os.getenv("TENDERLY_PROJECT", "").strip()

    if api_key and account and project:
        url = f"https://api.tenderly.co/api/v1/account/{account}/project/{project}/trace/{tx_hash}"
        headers = {"X-Access-Key": api_key}
    else:
        
        url = f"https://api.tenderly.co/api/v1/public-contract/{chain_id}/trace/{tx_hash}"
        headers = {}

    return url, headers


async def tenderly_trace(tx_hash: str, chain_id: int = 1) -> dict:
    """
    Fetch the full call trace for a transaction from Tenderly.

    Args:
        tx_hash:  Ethereum transaction hash (0x...)
        chain_id: EVM chain ID (default: 1 = Ethereum mainnet)

    Returns:
        Tenderly trace response dict
    """
    url, headers = _get_trace_url(tx_hash, chain_id)

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(url, headers=headers)
        response.raise_for_status()
        return response.json()
