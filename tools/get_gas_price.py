"""
Tool: get_gas_price
Returns current Ethereum gas prices (slow, average, fast).
"""

from tools.etherscan_client import etherscan_get


async def get_gas_price() -> str:
    """
    Get current Ethereum gas prices in Gwei.

    Returns:
        Formatted gas price information with slow / average / fast estimates
    """
    data = await etherscan_get({
        "module": "gastracker",
        "action": "gasoracle"
    })

    result = data.get("result", {})

    safe_gwei = result.get("SafeGasPrice", "N/A")
    propose_gwei = result.get("ProposeGasPrice", "N/A")
    fast_gwei = result.get("FastGasPrice", "N/A")
    base_fee = result.get("suggestBaseFee", "N/A")
    gas_used_ratio = result.get("gasUsedRatio", "N/A")

    # Estimate USD cost for a standard ETH transfer (21,000 gas)
    def estimate_usd(gwei: str, gas_units: int = 21000, eth_price_usd: float = 3000) -> str:
        try:
            cost_eth = (float(gwei) * 1e-9) * gas_units
            cost_usd = cost_eth * eth_price_usd
            return f"~${cost_usd:.4f}"
        except Exception:
            return "N/A"

    return (
        f"⛽ Ethereum Gas Prices\n"
        f"{'=' * 40}\n"
        f"🐢 Slow   : {safe_gwei} Gwei    {estimate_usd(safe_gwei)}\n"
        f"🚗 Average: {propose_gwei} Gwei    {estimate_usd(propose_gwei)}\n"
        f"🚀 Fast   : {fast_gwei} Gwei    {estimate_usd(fast_gwei)}\n"
        f"\n"
        f"Base Fee        : {base_fee} Gwei\n"
        f"Network Usage   : {gas_used_ratio}\n"
        f"\n"
        f"💡 Cost estimates based on 21,000 gas (standard ETH transfer)\n"
        f"   at ~$3,000 ETH price (update in code for accuracy)"
    )