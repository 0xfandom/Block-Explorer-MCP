"""
Etherscan API Client — V2
Handles all HTTP calls to Etherscan with rate limiting and error handling.
"""

import httpx
import os
from typing import Any

ETHERSCAN_BASE_URL = "https://api.etherscan.io/v2/api"  # V2 endpoint
CHAIN_ID = 1  # Ethereum Mainnet


async def etherscan_get(params: dict[str, Any]) -> dict:
    """
    Make a GET request to Etherscan API V2.
    Automatically injects the API key and chainid.
    """
    api_key = os.getenv("ETHERSCAN_API_KEY")
    if not api_key:
        raise ValueError("ETHERSCAN_API_KEY not set in environment variables.")

    params["apikey"] = api_key
    params["chainid"] = CHAIN_ID  # Required for V2

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(ETHERSCAN_BASE_URL, params=params)
        response.raise_for_status()
        data = response.json()

    # Etherscan returns status "0" on failure
    if data.get("status") == "0" and data.get("message") != "No transactions found":
        raise ValueError(f"Etherscan API error: {data.get('result', 'Unknown error')}")

    return data