"""
Tool: get_eth_balance
Returns the ETH balance of any Ethereum wallet address.
"""

from tools.etherscan_client import etherscan_get


async def get_eth_balance(address: str) -> str:
    """
    Get the ETH balance of a wallet address.

    Args:
        address: Ethereum wallet address (0x...)

    Returns:
        ETH balance as a formatted string
    """
    address = address.strip()

    data = await etherscan_get({
        "module": "account",
        "action": "balance",
        "address": address,
        "tag": "latest"
    })

    # Etherscan returns balance in Wei — convert to ETH
    wei_balance = int(data["result"])
    eth_balance = wei_balance / 10**18

    return (
        f"Address: {address}\n"
        f"Balance: {eth_balance:.6f} ETH\n"
        f"Balance (Wei): {wei_balance:,}"
    )