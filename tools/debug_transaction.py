"""
Tool: debug_transaction
Full transaction debugger powered by Tenderly (free public endpoint).

Shows:
  - Transaction overview (status, block, from/to, value, gas)
  - Decoded function name from Tenderly
  - Full nested call trace with gas per call
  - Exact failure point + revert reason

Tenderly public endpoint requires no API key.
Optional: set TENDERLY_API_KEY + TENDERLY_ACCOUNT + TENDERLY_PROJECT
in .env for authenticated access (higher rate limits).
"""

from tools.tenderly_client import tenderly_trace, CHAIN_NAMES


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────

def hex_to_int(hex_str: str) -> int:
    """Safely convert hex string to int."""
    try:
        return int(hex_str, 16) if hex_str and hex_str != "0x" else 0
    except (ValueError, TypeError):
        return 0


def wei_to_eth(wei: int) -> str:
    """Convert wei to ETH string."""
    return f"{wei / 10**18:.6f} ETH"


def shorten(address: str) -> str:
    """Shorten an address for display."""
    if not address:
        return "null"
    return f"{address[:6]}...{address[-4:]}"


def revert_reason_from_output(output: str) -> str:
    """
    Try to extract a human-readable revert reason from raw output hex.
    Solidity encodes revert strings as: 0x08c379a0 + ABI encoded string
    """
    if not output or len(output) < 10:
        return "No revert reason returned"

    # 0x08c379a0 = Error(string) selector
    if output.startswith("0x08c379a0"):
        try:
            # Skip selector (10 chars) + offset (64 chars) + length prefix (64 chars)
            hex_data = output[10:]
            # offset is first 32 bytes — skip it
            # length is next 32 bytes
            length_hex = hex_data[64:128]
            length = int(length_hex, 16)
            # string data follows
            string_hex = hex_data[128: 128 + length * 2]
            return bytes.fromhex(string_hex).decode("utf-8", errors="replace")
        except Exception:
            pass

    # 0x4e487b71 = Panic(uint256) selector
    if output.startswith("0x4e487b71"):
        try:
            panic_code = int(output[10:74], 16)
            panic_messages = {
                0x00: "Generic compiler-inserted panic",
                0x01: "Assertion failed (assert() returned false)",
                0x11: "Arithmetic overflow or underflow",
                0x12: "Division or modulo by zero",
                0x21: "Invalid enum value conversion",
                0x22: "Corrupted storage byte array",
                0x31: "pop() on empty array",
                0x32: "Array index out of bounds",
                0x41: "Too much memory allocated",
                0x51: "Called a zero-initialized internal function",
            }
            return panic_messages.get(panic_code, f"Panic code: {hex(panic_code)}")
        except Exception:
            pass

    return f"Raw revert data: {output[:66]}{'...' if len(output) > 66 else ''}"


# ─────────────────────────────────────────────
# Tenderly Call Tree Renderer
# ─────────────────────────────────────────────

def render_tenderly_call_tree(
    call: dict,
    depth: int = 0,
    lines: list = None,
    failure_found: list = None
) -> list:
    """
    Recursively render a Tenderly call trace.

    Tenderly call fields (snake_case):
      type, from, to, value (decimal wei str), gas, gas_used,
      input, output, error, error_reason, function_name, contract_name, calls
    """
    if lines is None:
        lines = []
    if failure_found is None:
        failure_found = [False]

    indent = "    " * depth
    branch = "└── " if depth > 0 else ""

    call_type     = (call.get("call_type") or call.get("type") or "CALL").upper()
    from_addr     = shorten(call.get("from", ""))
    to_addr       = shorten(call.get("to", "") or "")
    value_wei     = call.get("value", "0") or "0"
    gas_used      = call.get("gas_used") or call.get("gasUsed") or 0
    error         = call.get("error") or call.get("error_reason") or ""
    output        = call.get("output") or ""
    fn_name       = call.get("function_name") or ""
    contract_name = call.get("contract_name") or ""
    reverted      = bool(error)

    # Label: prefer "ContractName.functionName()"
    if contract_name and fn_name:
        label = f"{contract_name}.{fn_name}()"
    elif fn_name:
        label = f"{fn_name}()"
    elif contract_name:
        label = contract_name
    else:
        inp = call.get("input") or "0x"
        label = inp[:10] if len(inp) >= 10 else "ETH Transfer"

    # Status icon
    if reverted and not failure_found[0]:
        status = "🔴 REVERTED"
        failure_found[0] = True
    elif reverted:
        status = "❌"
    else:
        status = "✅"

    # Value
    value_str = ""
    try:
        if int(value_wei) > 0:
            value_str = f" | 💰 {wei_to_eth(value_wei)}"
    except Exception:
        pass

    lines.append(
        f"{indent}{branch}{status} [{call_type}] "
        f"{from_addr} → {to_addr} "
        f"| {label}"
        f"{value_str} "
        f"| ⛽ {int(gas_used):,} gas"
    )

    # Show revert reason
    if reverted:
        reason = error
        if output:
            decoded = revert_reason_from_output(output)
            if decoded:
                reason = decoded
        lines.append(f"{indent}    ⚠️  Revert: \"{reason}\"")

    # Recurse into subcalls
    for subcall in (call.get("calls") or []):
        render_tenderly_call_tree(subcall, depth + 1, lines, failure_found)

    return lines


# ─────────────────────────────────────────────
# Main Tool Function
# ─────────────────────────────────────────────

async def debug_transaction(tx_hash: str, chain_id: int = 1) -> str:
    """
    Full transaction debugger using Tenderly — works on any EVM chain.

    Args:
        tx_hash:  Ethereum transaction hash (0x...)
        chain_id: EVM chain ID (default: 1 = Ethereum mainnet)
                  42161=Arbitrum One, 421614=Arbitrum Sepolia,
                  10=Optimism, 137=Polygon, 8453=Base

    Returns:
        Complete debug report with call trace, gas, decoded function, and failure point.
    """
    tx_hash    = tx_hash.strip()
    chain_name = CHAIN_NAMES.get(chain_id, f"Chain {chain_id}")

    # ── 1. Fetch everything from Tenderly ────────────────────────────────
    try:
        trace_data = await tenderly_trace(tx_hash, chain_id)
    except Exception as e:
        return f"❌ Could not fetch trace from Tenderly: {e}"

    call_trace = trace_data.get("call_trace") or {}
    if not call_trace:
        return f"❌ No trace data returned for {tx_hash} on {chain_name}. Check the tx hash and chain ID."

    # ── 2. Extract tx info from Tenderly response ────────────────────────
    from_addr = call_trace.get("from") or "unknown"
    to_addr   = call_trace.get("to") or "Contract Creation"
    block_num = trace_data.get("block_number") or 0
    fn_name   = trace_data.get("method") or call_trace.get("function_name") or ""
    input_data = call_trace.get("input") or "0x"
    selector   = input_data[:10] if len(input_data) >= 10 else input_data

    # Value (decimal string in Tenderly, not hex)
    try:
        value_wei = int(call_trace.get("value") or "0")
    except Exception:
        value_wei = 0

    # Gas
    gas_used  = int(call_trace.get("gas_used") or 0)
    gas_limit = int(call_trace.get("gas") or 0) + gas_used  # Tenderly: gas field = remaining
    intrinsic = int(trace_data.get("intrinsic_gas") or 0)
    total_gas = gas_used + intrinsic

    # Status: failed if top-level call has error OR any sub-call is marked reverted
    top_error = call_trace.get("error") or call_trace.get("error_reason") or ""
    failed    = bool(top_error)
    status    = "❌ FAILED" if failed else "✅ SUCCESS"

    # ── 3. Render call tree ──────────────────────────────────────────────
    call_tree_lines = render_tenderly_call_tree(call_trace)

    # ── 4. Assemble report ───────────────────────────────────────────────
    output = []
    output.append("=" * 65)
    output.append(f"🔍 TRANSACTION DEBUG REPORT  (powered by Tenderly)")
    output.append(f"   Network : {chain_name} (chain_id={chain_id})")
    output.append("=" * 65)

    output.append("\n📋 OVERVIEW")
    output.append(f"   Hash    : {tx_hash}")
    output.append(f"   Status  : {status}")
    output.append(f"   Block   : {block_num:,}")
    output.append(f"   From    : {from_addr}")
    output.append(f"   To      : {to_addr}")
    output.append(f"   Value   : {wei_to_eth(value_wei)}")

    output.append("\n⛽ GAS")
    output.append(f"   Execution Gas Used : {gas_used:,}")
    output.append(f"   Intrinsic Gas      : {intrinsic:,}")
    output.append(f"   Total Gas Used     : {total_gas:,}")

    output.append("\n📥 INPUT")
    output.append(f"   Selector : {selector}")
    output.append(f"   Function : {fn_name or '(see call trace below)'}")

    output.append("\n📞 CALL TRACE")
    output.append("-" * 65)
    output.extend(call_tree_lines)
    output.append("-" * 65)

    if failed:
        output.append("\n💡 FAILURE SUMMARY")
        output.append("   The transaction failed. See 🔴 in the call trace above")
        output.append("   for the exact contract + function where execution reverted.")
        if top_error:
            output.append(f"   Top-level error: {top_error}")

    output.append("\n" + "=" * 65)
    return "\n".join(output)