"""
Tool: get_transactions
Returns the transaction history of any Ethereum wallet address.
"""

from tools.etherscan_client import etherscan_get
from datetime import datetime


async def get_transactions(address: str, limit: int = 10) -> str:
    """
    Get recent transactions of a wallet address.

    Args:
        address: Ethereum wallet address (0x...)
        limit: Number of transactions to return (default: 10, max: 100)

    Returns:
        Formatted list of recent transactions
    """
    address = address.strip()
    limit = min(limit, 100)  # Cap at 100

    data = await etherscan_get({
        "module": "account",
        "action": "txlist",
        "address": address,
        "startblock": 0,
        "endblock": 99999999,
        "page": 1,
        "offset": limit,
        "sort": "desc"   # Most recent first
    })

    txns = data.get("result", [])

    if not txns:
        return f"No transactions found for address: {address}"

    lines = [f"Recent {len(txns)} transactions for {address}:\n"]
    lines.append("=" * 60)

    for i, tx in enumerate(txns, 1):
        # Convert timestamp to readable date
        timestamp = datetime.utcfromtimestamp(int(tx["timeStamp"])).strftime("%Y-%m-%d %H:%M UTC")

        # Convert value from Wei to ETH
        eth_value = int(tx["value"]) / 10**18

        # Determine direction
        is_incoming = tx["to"].lower() == address.lower()
        direction = "⬅ IN " if is_incoming else "➡ OUT"

        # Shorten addresses for readability
        from_addr = tx["from"][:6] + "..." + tx["from"][-4:]
        to_addr = tx["to"][:6] + "..." + tx["to"][-4:] if tx["to"] else "Contract Creation"

        status = "✅" if tx["isError"] == "0" else "❌ FAILED"

        lines.append(
            f"\n[{i}] {status} {direction} | {timestamp}"
            f"\n    Hash : {tx['hash']}"
            f"\n    From : {from_addr}"
            f"\n    To   : {to_addr}"
            f"\n    Value: {eth_value:.6f} ETH"
            f"\n    Gas  : {int(tx['gasUsed']):,} used"
        )
        lines.append("-" * 60)

    return "\n".join(lines)