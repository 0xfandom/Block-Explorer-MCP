"""
Alchemy RPC Client
Handles JSON-RPC calls to Alchemy for advanced transaction tracing.
"""

import httpx
import os
from typing import Any


def get_alchemy_url() -> str:
    api_key = os.getenv("ALCHEMY_API_KEY")
    if not api_key:
        raise ValueError("ALCHEMY_API_KEY not set in environment variables.")
    return f"https://eth-mainnet.g.alchemy.com/v2/{api_key}"


async def rpc_call(method: str, params: list[Any]) -> Any:
    """
    Make a JSON-RPC call to Alchemy.

    Args:
        method: RPC method name (e.g. "debug_traceTransaction")
        params: List of parameters for the method

    Returns:
        The 'result' field from the JSON-RPC response
    """
    url = get_alchemy_url()

    payload = {
        "jsonrpc": "2.0",
        "id":      1,
        "method":  method,
        "params":  params,
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        data = response.json()

    if "error" in data:
        raise ValueError(f"Alchemy RPC error: {data['error'].get('message', 'Unknown error')}")

    return data.get("result")


async def get_transaction(tx_hash: str) -> dict:
    """Fetch raw transaction details via eth_getTransactionByHash."""
    return await rpc_call("eth_getTransactionByHash", [tx_hash])


async def get_transaction_receipt(tx_hash: str) -> dict:
    """Fetch transaction receipt (status, gas used, logs)."""
    return await rpc_call("eth_getTransactionReceipt", [tx_hash])


async def trace_transaction(tx_hash: str) -> dict:
    """
    Get full call trace of a transaction using debug_traceTransaction.
    Uses callTracer for a structured call tree.

    Note: Requires Alchemy Growth plan or above for debug_traceTransaction.
    Falls back to structLogs if callTracer is not available.
    """
    try:
        # callTracer gives a clean nested call tree — preferred
        result = await rpc_call(
            "debug_traceTransaction",
            [tx_hash, {"tracer": "callTracer", "tracerConfig": {"withLog": True}}]
        )
        return {"type": "callTracer", "trace": result}
    except ValueError:
        # Fallback: structLogs (available on free tier)
        result = await rpc_call(
            "debug_traceTransaction",
            [tx_hash, {}]
        )
        return {"type": "structLogs", "trace": result}