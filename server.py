import asyncio
import logging
import sys
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr
)
logger = logging.getLogger("etherscan-mcp")

from tools import (
    get_eth_balance,
    get_transactions,
    get_token_holdings,
    get_gas_price,
    debug_transaction,
    get_contract_source,
    simulate_contract,
)

mcp = FastMCP(
    name="etherscan-mcp",
    instructions=(
        "You are a blockchain data assistant with access to Ethereum on-chain data. "
        "Use these tools to answer questions about wallets, transactions, token balances, "
        "and network gas prices. Always present blockchain data clearly and explain "
        "what the data means in plain English. "
        "IMPORTANT: When calling simulate_contract_tool, NEVER provide or invent a "
        "from_address unless the user explicitly gives you one. Leave from_address "
        "completely empty — the tool will automatically use the correct whale wallet "
        "for that chain. Using 0x000...001 or any made-up address will cause failures."
    )
)


@mcp.tool(
    description=(
        "Get the current ETH balance of any Ethereum wallet address. "
        "Returns balance in both ETH and Wei."
    )
)
async def get_eth_balance_tool(address: str) -> str:
    """
    Args:
        address: Ethereum wallet address (e.g. 0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045)
    """
    logger.info(f"Fetching ETH balance for: {address}")
    try:
        return await get_eth_balance(address)
    except Exception as e:
        logger.error(f"Error fetching balance: {e}")
        return f"❌ Error fetching balance for {address}: {str(e)}"


@mcp.tool(
    description=(
        "Get the recent transaction history of any Ethereum wallet address. "
        "Returns transaction hash, direction (in/out), value in ETH, timestamp, and status."
    )
)
async def get_transactions_tool(address: str, limit: int = 10) -> str:
    """
    Args:
        address: Ethereum wallet address
        limit: Number of transactions to return (default: 10, max: 100)
    """
    logger.info(f"Fetching transactions for: {address}, limit: {limit}")
    try:
        return await get_transactions(address, limit)
    except Exception as e:
        logger.error(f"Error fetching transactions: {e}")
        return f"❌ Error fetching transactions for {address}: {str(e)}"


@mcp.tool(
    description=(
        "Get all ERC-20 token holdings of any Ethereum wallet address. "
        "Returns token name, symbol, and current balance for each token held."
    )
)
async def get_token_holdings_tool(address: str) -> str:
    """
    Args:
        address: Ethereum wallet address
    """
    logger.info(f"Fetching token holdings for: {address}")
    try:
        return await get_token_holdings(address)
    except Exception as e:
        logger.error(f"Error fetching token holdings: {e}")
        return f"❌ Error fetching token holdings for {address}: {str(e)}"


@mcp.tool(
    description=(
        "Get the current Ethereum network gas prices. "
        "Returns slow, average, and fast gas estimates in Gwei, "
        "plus estimated USD cost for a standard ETH transfer."
    )
)
async def get_gas_price_tool() -> str:
    logger.info("Fetching current gas prices")
    try:
        return await get_gas_price()
    except Exception as e:
        logger.error(f"Error fetching gas price: {e}")
        return f"❌ Error fetching gas prices: {str(e)}"


@mcp.tool(
    description=(
        "Full transaction debugger. Given a transaction hash: returns complete call trace, "
        "which function failed and why, gas used per call, decoded input arguments, "
        "and the exact revert reason. Works for both successful and failed transactions. "
        "Supports any EVM chain: 1=Ethereum, 42161=Arbitrum, 10=Optimism, 137=Polygon, 8453=Base."
    )
)
async def debug_transaction_tool(tx_hash: str, chain_id: int = 1) -> str:
    """
    Args:
        tx_hash:  Ethereum transaction hash (0x...)
        chain_id: EVM chain ID (default: 1 = Ethereum mainnet)
    """
    logger.info(f"Debugging transaction: {tx_hash} on chain_id={chain_id}")
    try:
        return await debug_transaction(tx_hash, chain_id)
    except Exception as e:
        logger.error(f"Error debugging transaction: {e}")
        return f"❌ Error debugging transaction {tx_hash}: {str(e)}"


@mcp.tool(
    description=(
        "For any verified Ethereum contract: finds its GitHub repository, "
        "locates the exact .sol file, and returns the full source code. "
        "If contract is not verified on Etherscan, says so clearly."
    )
)
async def get_contract_source_tool(address: str) -> str:
    logger.info(f"Contract source: {address}")
    try:
        return await get_contract_source(address)
    except Exception as e:
        return f"❌ Error: {e}"


@mcp.tool(
    description=(
        "Simulate any contract function call using Tenderly — no fork setup needed. "
        "Supports multiple chains: ethereum, bsc, polygon, arbitrum, optimism, base, avalanche. "
        "from_address is OPTIONAL — if not provided, automatically uses the Binance hot wallet "
        "for the target chain, which already holds every major token and has approved every "
        "major DeFi protocol. DO NOT invent or guess a from_address — omit it to use the default. "
        "Returns: execution status, gas used, asset changes, emitted events, and call trace."
    )
)
async def simulate_contract_tool(
    contract_address: str,
    function_name:    str,
    args:             str   = "",
    value_eth:        float = 0.0,
    chain:            str   = "ethereum",
    from_address:     str   = "",        # ← optional, last, defaults to chain whale
) -> str:
    """
    Args:
        contract_address: Contract address (0x...)
        function_name:    Function to simulate e.g. "mint", "transfer", "swap"
        args:             Comma-separated arguments e.g. "1000000" or "0xABC,500"
        value_eth:        Native token to send with the call (default 0)
        chain:            Chain name or ID: "ethereum","bsc","polygon","arbitrum" etc.
        from_address:     OPTIONAL — leave empty to auto-use the Binance hot wallet for the chain
    """
    logger.info(f"Simulating {function_name} on {contract_address} (chain: {chain}, from: {from_address or 'auto-whale'})")
    try:
        return await simulate_contract(
            contract_address = contract_address,
            function_name    = function_name,
            from_address     = from_address,
            args             = args,
            value_eth        = value_eth,
            chain            = chain,
        )
    except Exception as e:
        return f"❌ Error: {e}"


if __name__ == "__main__":
    logger.info("🚀 Starting Etherscan MCP Server...")
    logger.info("📦 Tools: get_eth_balance, get_transactions, get_token_holdings, get_gas_price, debug_transaction, get_contract_source, simulate_contract")
    mcp.run(transport="stdio")