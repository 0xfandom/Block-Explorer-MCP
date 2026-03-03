"""
Tool: get_token_holdings
Returns all ERC-20 token holdings of any Ethereum wallet address.
"""

from tools.etherscan_client import etherscan_get
from collections import defaultdict


async def get_token_holdings(address: str) -> str:
    """
    Get all ERC-20 token balances of a wallet address.

    Args:
        address: Ethereum wallet address (0x...)

    Returns:
        Formatted list of ERC-20 token holdings
    """
    address = address.strip()

    # Fetch ERC-20 token transfer events to discover holdings
    data = await etherscan_get({
        "module": "account",
        "action": "tokentx",
        "address": address,
        "startblock": 0,
        "endblock": 99999999,
        "sort": "desc"
    })

    txns = data.get("result", [])

    if not txns:
        return f"No ERC-20 token activity found for address: {address}"

    # Track unique tokens held (we derive from transfer history)
    tokens_seen: dict[str, dict] = {}

    for tx in txns:
        contract = tx["contractAddress"].lower()
        if contract not in tokens_seen:
            tokens_seen[contract] = {
                "name": tx.get("tokenName", "Unknown"),
                "symbol": tx.get("tokenSymbol", "???"),
                "decimals": int(tx.get("tokenDecimal", 18)),
                "contract": tx["contractAddress"],
            }

    # Now fetch actual current balance for each token
    lines = [f"ERC-20 Token Holdings for {address}:\n"]
    lines.append("=" * 60)

    found_tokens = []

    for contract_addr, token_info in tokens_seen.items():
        try:
            balance_data = await etherscan_get({
                "module": "account",
                "action": "tokenbalance",
                "contractaddress": contract_addr,
                "address": address,
                "tag": "latest"
            })

            raw_balance = int(balance_data["result"])
            if raw_balance == 0:
                continue  # Skip zero balance tokens

            decimals = token_info["decimals"]
            readable_balance = raw_balance / (10 ** decimals)

            found_tokens.append({
                "symbol": token_info["symbol"],
                "name": token_info["name"],
                "balance": readable_balance,
                "contract": token_info["contract"]
            })

        except Exception:
            continue  # Skip tokens that error

    if not found_tokens:
        return f"No active ERC-20 token balances found for: {address}"

    # Sort by symbol alphabetically
    found_tokens.sort(key=lambda x: x["symbol"])

    for i, token in enumerate(found_tokens, 1):
        contract_short = token["contract"][:6] + "..." + token["contract"][-4:]
        lines.append(
            f"\n[{i}] {token['symbol']} — {token['name']}"
            f"\n    Balance : {token['balance']:,.6f} {token['symbol']}"
            f"\n    Contract: {contract_short}"
        )
        lines.append("-" * 40)

    lines.append(f"\nTotal unique tokens held: {len(found_tokens)}")

    return "\n".join(lines)