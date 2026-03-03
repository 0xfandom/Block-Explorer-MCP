"""
4byte.directory Client
Decodes raw function selectors (first 4 bytes of tx input) into human-readable names.

Example:
    0xa9059cbb  →  transfer(address,uint256)
    0x23b872dd  →  transferFrom(address,address,uint256)
"""

import httpx

FOURBYTE_URL = "https://www.4byte.directory/api/v1/signatures/"

# Common selectors hardcoded as fast local cache (avoids API call for most common fns)
KNOWN_SELECTORS: dict[str, str] = {
    "0xa9059cbb": "transfer(address,uint256)",
    "0x23b872dd": "transferFrom(address,address,uint256)",
    "0x095ea7b3": "approve(address,uint256)",
    "0x70a08231": "balanceOf(address)",
    "0x18160ddd": "totalSupply()",
    "0xd0e30db0": "deposit()",
    "0x2e1a7d4d": "withdraw(uint256)",
    "0x38ed1739": "swapExactTokensForTokens(uint256,uint256,address[],address,uint256)",
    "0x7ff36ab5": "swapExactETHForTokens(uint256,address[],address,uint256)",
    "0x18cbafe5": "swapExactTokensForETH(uint256,uint256,address[],address,uint256)",
    "0x5c11d795": "swapExactTokensForTokensSupportingFeeOnTransferTokens(uint256,uint256,address[],address,uint256)",
    "0xfb3bdb41": "swapETHForExactTokens(uint256,address[],address,uint256)",
    "0x022c0d9f": "swap(uint256,uint256,address,bytes)",
    "0x6a627842": "mint(address)",
    "0x89afcb44": "burn(address)",
    "0xe8e33700": "addLiquidity(address,address,uint256,uint256,uint256,uint256,address,uint256)",
    "0xf305d719": "addLiquidityETH(address,uint256,uint256,uint256,address,uint256)",
    "0xac9650d8": "multicall(bytes[])",
    "0x5ae401dc": "multicall(uint256,bytes[])",
    "0x1f00ca74": "getAmountsIn(uint256,address[])",
    "0xd06ca61f": "getAmountsOut(uint256,address[])",
    "0x":         "ETH Transfer (no input data)",
}


async def decode_selector(selector: str) -> str:
    """
    Decode a function selector to its signature.

    Args:
        selector: First 4 bytes of tx input as hex string (e.g. "0xa9059cbb")

    Returns:
        Human-readable function signature or "Unknown(selector)"
    """
    if not selector or selector == "0x":
        return "ETH Transfer (no input data)"

    # Normalize — take only first 10 chars (0x + 8 hex chars)
    selector = selector[:10].lower()

    # Check local cache first
    if selector in KNOWN_SELECTORS:
        return KNOWN_SELECTORS[selector]

    # Query 4byte.directory
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                FOURBYTE_URL,
                params={"hex_signature": selector}
            )
            response.raise_for_status()
            data = response.json()

        results = data.get("results", [])
        if results:
            # Return the most common result (lowest ID = oldest = most likely correct)
            best = min(results, key=lambda x: x.get("id", 9999))
            return best.get("text_signature", f"Unknown({selector})")

    except Exception:
        pass  # If 4byte is down, fall through

    return f"Unknown({selector})"


async def decode_input_data(input_hex: str) -> dict:
    """
    Decode full input data — extracts selector and attempts parameter decode.

    Args:
        input_hex: Full tx input as hex string

    Returns:
        Dict with selector, function name, and raw params
    """
    if not input_hex or input_hex == "0x":
        return {
            "selector":  "0x",
            "function":  "ETH Transfer (no input data)",
            "raw_params": ""
        }

    selector = input_hex[:10]
    raw_params = input_hex[10:] if len(input_hex) > 10 else ""
    function_name = await decode_selector(selector)

    return {
        "selector":   selector,
        "function":   function_name,
        "raw_params": raw_params if raw_params else "none"
    }