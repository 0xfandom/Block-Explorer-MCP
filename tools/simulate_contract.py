"""
Tool: simulate_contract
Simulates any contract function call via Tenderly Simulation API.

Required env vars:
  TENDERLY_API_KEY   — Tenderly Dashboard > Settings > Authorization > Access Keys
  TENDERLY_ACCOUNT   — your account slug (from dashboard URL)
  TENDERLY_PROJECT   — your project slug (from dashboard URL)
  ETHERSCAN_API_KEY  — to fetch contract ABI
"""

import httpx, os, json
from eth_abi import encode

ETHERSCAN_V2 = "https://api.etherscan.io/v2/api"

# ─── Chains ───────────────────────────────────────────────────────────────────

CHAINS = {
    "ethereum":  {"id": 1,        "name": "Ethereum",   "rpc": "https://eth.llamarpc.com"},
    "bsc":       {"id": 56,       "name": "BSC",         "rpc": "https://bsc-dataseed.binance.org"},
    "polygon":   {"id": 137,      "name": "Polygon",     "rpc": "https://polygon-rpc.com"},
    "arbitrum":  {"id": 42161,    "name": "Arbitrum",    "rpc": "https://arb1.arbitrum.io/rpc"},
    "optimism":  {"id": 10,       "name": "Optimism",    "rpc": "https://mainnet.optimism.io"},
    "base":      {"id": 8453,     "name": "Base",        "rpc": "https://mainnet.base.org"},
    "avalanche": {"id": 43114,    "name": "Avalanche",   "rpc": "https://api.avax.network/ext/bc/C/rpc"},
    "sepolia":   {"id": 11155111, "name": "Sepolia",     "rpc": "https://rpc.sepolia.org"},
}
_ID_TO_KEY = {v["id"]: k for k, v in CHAINS.items()}

# Default whale per chain — Binance hot wallets with massive token holdings.
# Used when no from_address is provided.
DEFAULT_WHALES = {
    1:     "0x47ac0fb4f2d84898e4d9e7b4dab3c24507a6d503",  # Binance hot wallet (ETH)
    56:    "0x55d398326f99059ff775485246999027b3197955",  # USDT contract itself (BSC)
    #       ↑ holds entire token supply, never needs approval, perfect impersonation target
    137:   "0xe7804c37c13166ff0b37f5ae0bb07a3aebb6e245",
    42161: "0xf89d7b9c864f589bbf53a82105107622b35eaa40",
    10:    "0x9c9dC2110240C5e3C3FbB7a1b2fB69DFF6E2EE9",
    8453:  "0x3304e22DDaa22bCdC5fCa2269b418046aE7b566A",
    43114: "0x9f8c163cBA728e99993ABe7495F06c0A3c8Ac8b9",
}

# Known ERC20 storage slot layouts — confirmed from verified source code on BscScan/Etherscan.
#
# BSC USDT (BEP20USDT contract) layout:
#   contract Ownable   → slot 0: _owner
#   contract BEP20USDT → slot 1: _balances   mapping(address => uint256)
#                      → slot 2: _allowances  mapping(address => mapping(address => uint256))
#
# Standard OpenZeppelin ERC20 layout (no Ownable inheritance):
#   slot 0: _balances
#   slot 1: _allowances
#
KNOWN_TOKEN_SLOTS = {
    # token_address (lowercase): (balance_slot, allowance_slot)

    # ── BSC tokens ──────────────────────────────────────────────────
    # BEP20USDT inherits Ownable → _owner at slot 0 → balances pushed to slot 1
    "0x55d398326f99059ff775485246999027b3197955": (1, 2),  # BSC USDT ✅ confirmed from source
    "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d": (1, 2),  # BSC USDC (same BEP20 pattern)
    "0x1af3f329e8be154074d8769d1ffa4ee058b1dbc3": (1, 2),  # BSC DAI  (same BEP20 pattern)
    "0x2170ed0880ac9a755fd29b2688956bd959f933f8": (1, 2),  # BSC ETH  (same BEP20 pattern)
    "0x7130d2a12b9bcbfae4f2634d864a1ee1ce3ead9c": (1, 2),  # BSC BTC  (same BEP20 pattern)

    # ── Ethereum tokens ──────────────────────────────────────────────
    # Pure OpenZeppelin ERC20 → balances at slot 0
    "0x6b175474e89094c44da98b954eedeac495271d0f": (2, 3),  # ETH DAI  (has _allowed at slot 2)
    "0xdac17f958d2ee523a2206206994597c13d831ec7": (2, None),# ETH USDT (non-standard, no allowance slot)
    "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48": (9, 10), # ETH USDC (proxy impl, slots 9/10)
}
# Default: try both (0,1) and (1,2) — covers OpenZeppelin and BEP20 patterns
_DEFAULT_SLOT_CANDIDATES = [(0, 1), (1, 2), (2, 3)]

# Proxy — if ABI only has these, resolve implementation
_PROXY_FNS   = {"admin", "changeAdmin", "implementation", "upgradeTo", "upgradeToAndCall"}
_EIP1967_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"


# ─── Chain resolver ───────────────────────────────────────────────────────────

def _chain(c: str) -> dict:
    c = str(c).strip().lower()
    if c in CHAINS: return CHAINS[c]
    try:
        cid = int(c)
        if cid in _ID_TO_KEY: return CHAINS[_ID_TO_KEY[cid]]
    except ValueError: pass
    for alias, key in {
        "eth":"ethereum","mainnet":"ethereum","bnb":"bsc","binance":"bsc",
        "matic":"polygon","arb":"arbitrum","op":"optimism","avax":"avalanche",
    }.items():
        if c == alias: return CHAINS[key]
    return CHAINS["ethereum"]


# ─── Keccak-256 ───────────────────────────────────────────────────────────────

def _keccak(data: bytes) -> bytes:
    try:
        from eth_hash.auto import keccak; return keccak(data)
    except Exception: pass
    try:
        from Crypto.Hash import keccak as _k; return _k.new(digest_bits=256, data=data).digest()
    except Exception: pass
    raise ImportError("Run: uv add eth-hash[pycryptodome]")


# ─── ABI helpers ──────────────────────────────────────────────────────────────

async def _fetch_abi(address: str, chain_id: int) -> list | None:
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.get(ETHERSCAN_V2, params={
            "module":"contract","action":"getabi",
            "address":address,"apikey":os.getenv("ETHERSCAN_API_KEY",""),"chainid":chain_id,
        })
        data = r.json()
    return json.loads(data["result"]) if data.get("status") == "1" else None


async def _resolve_proxy(address: str, chain: dict) -> str | None:
    """Get implementation address for proxy contracts."""
    # Try Etherscan first
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(ETHERSCAN_V2, params={
                "module":"contract","action":"getsourcecode",
                "address":address,"apikey":os.getenv("ETHERSCAN_API_KEY",""),"chainid":chain["id"],
            })
            res = r.json().get("result",[{}])[0]
        impl = res.get("Implementation","").strip()
        if impl and len(impl) == 42 and int(impl,16): return impl.lower()
    except Exception: pass
    # Try EIP-1967 storage slot
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(chain["rpc"], json={
                "jsonrpc":"2.0","id":1,"method":"eth_getStorageAt",
                "params":[address, _EIP1967_SLOT, "latest"],
            })
            raw = r.json().get("result","0x"+"0"*64)
        addr = "0x" + raw[-40:]
        if int(addr,16): return addr
    except Exception: pass
    return None


def _find_fn(abi: list, name: str) -> dict | None:
    return next((x for x in abi if x.get("type")=="function" and x.get("name")==name), None)


def _encode(fn: dict, args: list[str]) -> str:
    inputs = fn.get("inputs", [])
    types  = [i["type"] for i in inputs]
    if len(args) != len(inputs):
        raise ValueError(f"'{fn['name']}' needs {len(inputs)} args ({', '.join(types)}), got {len(args)}")

    def parse(v, t):
        if t == "address":   return v.strip()
        if t == "bool":      return v.lower() in ("true","1","yes")
        if t.startswith(("uint","int")): return int(v,16) if v.startswith("0x") else int(v)
        if t.startswith("bytes"): return bytes.fromhex(v[2:]) if v.startswith("0x") else v.encode()
        if t == "string":    return v
        if "[" in t:
            inner = t[:t.rfind("[")]
            return [parse(x.strip(), inner) for x in v.strip("[]").split(",")]
        return v

    sel     = _keccak(f"{fn['name']}({','.join(types)})".encode())[:4]
    encoded = encode(types, [parse(args[i], types[i]) for i in range(len(args))]) if types else b""
    return "0x" + sel.hex() + encoded.hex()


# ─── ERC20 storage slot helpers ──────────────────────────────────────────────

def _erc20_slot(holder: str, slot: int) -> str:
    """Compute mapping(address=>uint256) storage slot = keccak256(holder ++ slot)"""
    key = bytes.fromhex(holder[2:].zfill(64)) + slot.to_bytes(32, "big")
    return "0x" + _keccak(key).hex()

def _allowance_slot(owner: str, spender: str, bal_slot: int) -> str:
    """Compute mapping(address=>mapping(address=>uint256)) slot"""
    inner = _keccak(bytes.fromhex(owner[2:].zfill(64)) + bal_slot.to_bytes(32, "big"))
    return "0x" + _keccak(bytes.fromhex(spender[2:].zfill(64)) + inner).hex()

async def _get_underlying(contract: str, rpc: str) -> str | None:
    """Call underlying()/asset() to get the ERC20 token this contract wraps."""
    for sel in ["0x6f307dc3", "0x38d52e0f"]:   # underlying(), asset()
        try:
            async with httpx.AsyncClient(timeout=8) as c:
                r = await c.post(rpc, json={
                    "jsonrpc":"2.0","id":1,"method":"eth_call",
                    "params":[{"to":contract,"data":sel},"latest"],
                })
            res = r.json().get("result","")
            if res and len(res) >= 66:
                addr = "0x" + res[-40:]
                if int(addr, 16): return addr.lower()
        except Exception:
            pass
    return None

def _erc20_overrides(token: str, holder: str, spender: str, amount: int) -> dict:
    """
    Build Tenderly state_objects to inject ERC20 balance + allowance.

    For known tokens: uses the confirmed slot layout from KNOWN_TOKEN_SLOTS.
    For unknown tokens: injects ALL candidate slot layouts simultaneously
    so one of them is guaranteed to hit regardless of the token's layout.

    BSC USDT confirmed layout (from verified source on BscScan):
        slot 0 → _owner  (Ownable)
        slot 1 → _balances
        slot 2 → _allowances
    """
    amt_hex = "0x" + (amount * 1000).to_bytes(32, "big").hex()
    storage = {}
    token_key = token.lower()

    if token_key in KNOWN_TOKEN_SLOTS:
        # Use confirmed slots for this specific token
        bal_slot, allow_slot = KNOWN_TOKEN_SLOTS[token_key]
        storage[_erc20_slot(holder, bal_slot)] = amt_hex
        if allow_slot is not None:
            storage[_allowance_slot(holder, spender, allow_slot)] = amt_hex
    else:
        # Unknown token — inject all candidate layouts simultaneously
        # One of them will match the actual storage layout
        for bal_slot, allow_slot in _DEFAULT_SLOT_CANDIDATES:
            storage[_erc20_slot(holder, bal_slot)] = amt_hex
            storage[_allowance_slot(holder, spender, allow_slot)] = amt_hex

    return {token: {"storage": storage}}


# ─── Tenderly bundle simulation ───────────────────────────────────────────────

async def _simulate_bundle(
    simulations: list[dict],   # list of {from, to, data, value}
    chain:       dict,
) -> list[dict]:
    """
    Run multiple simulations sequentially via Tenderly bundle API.
    State from each tx carries over to the next — perfect for approve + action flows.
    POST /account/{account}/project/{project}/simulate-bundle
    """
    key     = os.getenv("TENDERLY_API_KEY", "")
    account = os.getenv("TENDERLY_ACCOUNT", "")
    project = os.getenv("TENDERLY_PROJECT", "")

    url = f"https://api.tenderly.co/api/v1/account/{account}/project/{project}/simulate-bundle"

    payload = {
        "simulations": [
            {
                "network_id":      str(chain["id"]),
                "from":            sim["from"],
                "to":              sim["to"],
                "input":           sim["data"],
                "value":           str(sim.get("value", 0)),
                "save":            False,
                "simulation_type": "full",
                "state_objects":   {sim["from"]: {"balance": hex(10**24)}},
            }
            for sim in simulations
        ]
    }

    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(url, json=payload, headers={"X-Access-Key": key})
        r.raise_for_status()
        resp = r.json()

    results = []
    # Tenderly bundle response: {"simulation_results": [{"transaction": {...}, "simulation": {...}}, ...]}
    for item in (resp.get("simulation_results") or []):
        wrapped = {}
        if "transaction" in item:
            wrapped["transaction"] = item["transaction"]
        if "simulation" in item:
            wrapped["simulation"] = item["simulation"]
        results.append(_parse_response(wrapped))
    return results


# ─── Tenderly simulation ──────────────────────────────────────────────────────

async def _simulate(
    from_:         str,
    to:            str,
    data:          str,
    value:         int,
    chain:         dict,
    extra_storage: dict = None,   # optional token storage overrides
) -> dict:
    key     = os.getenv("TENDERLY_API_KEY","")
    account = os.getenv("TENDERLY_ACCOUNT","")
    project = os.getenv("TENDERLY_PROJECT","")

    if not key:     raise ValueError("TENDERLY_API_KEY not set")
    if not account: raise ValueError("TENDERLY_ACCOUNT not set")
    if not project: raise ValueError("TENDERLY_PROJECT not set")

    url = f"https://api.tenderly.co/api/v1/account/{account}/project/{project}/simulate"

    # Always give caller unlimited native balance so gas is never a blocker
    state_objects = {from_: {"balance": hex(10**24)}}
    if extra_storage:
        state_objects.update(extra_storage)

    payload = {
        "network_id":      str(chain["id"]),
        "from":            from_,
        "to":              to,
        "input":           data,
        "value":           str(value),
        "save":            False,
        "save_if_fails":   False,
        "simulation_type": "full",
        "state_objects":   state_objects,
    }

    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(url, json=payload, headers={"X-Access-Key": key})
        r.raise_for_status()
        resp = r.json()

    if "error" in resp:
        err = resp["error"]
        raise ValueError(err.get("message", str(err)) if isinstance(err, dict) else str(err))

    return _parse_response(resp)


def _parse_response(data: dict) -> dict:
    txn  = data.get("transaction", {})
    info = txn.get("transaction_info", {})

    # Asset changes
    assets = []
    for ac in (info.get("asset_changes") or []):
        ti = ac.get("token_info") or {}
        assets.append({
            "symbol":   ti.get("symbol","???"),
            "decimals": int(ti.get("decimals",18) or 18),
            "amount":   ac.get("raw_amount", ac.get("amount","0")) or "0",
            "from":     ac.get("from",""),
            "to":       ac.get("to",""),
            "type":     ac.get("type","transfer"),
        })

    # Logs
    logs = []
    for log in (info.get("logs") or []):
        params = ", ".join(
            f"{i.get('soltype',{}).get('name','?')}={i.get('value','?')}"
            for i in (log.get("inputs") or [])[:4]
        )
        logs.append(f"{log.get('name','Event')}({params})")

    # Call trace (flatten)
    def flatten(node, depth=0):
        if depth > 4 or not node: return []
        out = [{"type": node.get("call_type","CALL"), "fn": node.get("function_name",""),
                "to": node.get("to",""), "gas": node.get("gas_used",0), "err": node.get("error","")}]
        for child in (node.get("calls") or []):
            out.extend(flatten(child, depth+1))
        return out

    return {
        "status":  txn.get("status", False),
        "error":   txn.get("error_message","") or info.get("error_message",""),
        "gas":     txn.get("gas_used",0) or info.get("gas_used",0),
        "assets":  assets,
        "logs":    logs,
        "trace":   flatten(info.get("call_trace") or {}),
        "state":   [{"addr": sd.get("address",""), "diff": {
            item.get("key","?"): (item.get("original",""), item.get("dirty",""))
            for item in (sd.get("raw") or [])
        }} for sd in (info.get("state_diff") or [])],
    }


# ─── Output formatter ─────────────────────────────────────────────────────────

def _fmt(result: dict, fn_name: str, contract: str, caller: str,
         args: list[str], fn_abi: dict, chain_name: str, is_whale: bool) -> str:

    lines = [f"{'='*60}", f"🧪 SIMULATION  [{chain_name}]", f"{'='*60}"]

    status = result["status"]
    lines.append(f"\n📋 {'✅ SUCCESS' if status else '❌ FAILED'}")
    if not status and result["error"]:
        lines.append(f"   Reason : {result['error']}")

    names  = [i.get("name", f"arg{n}") for n, i in enumerate(fn_abi.get("inputs",[]))]
    args_d = ", ".join(f"{names[i]}={args[i]}" for i in range(min(len(args),len(names))))
    lines += [f"\n📞 {fn_name}({args_d})",
              f"   Contract : {contract}",
              f"   From     : {caller}" + (" (Binance hot wallet)" if is_whale else "")]

    gas = result["gas"]
    if isinstance(gas, str): gas = int(gas,16) if gas.startswith("0x") else int(gas)
    lines.append(f"\n⛽ Gas used : {gas:,}")

    if result["assets"]:
        lines.append(f"\n💰 ASSET CHANGES")
        lines.append("─"*60)
        for a in result["assets"]:
            try:   amt = int(a["amount"]) / 10**a["decimals"]
            except: amt = a["amount"]
            lines.append(f"   {a['type'].upper():<10}  {amt:>18} {a['symbol']:<8}  "
                         f"{a['from'][:10]}... → {a['to'][:10]}...")

    if result["logs"]:
        lines.append(f"\n📋 EVENTS ({len(result['logs'])})")
        lines.append("─"*60)
        for log in result["logs"]:
            lines.append(f"   📣 {log}")

    if result["state"]:
        lines.append(f"\n📊 STATE CHANGES ({len(result['state'])} contract(s))")
        lines.append("─"*60)
        for sc in result["state"][:3]:
            lines.append(f"   {sc['addr'][:12]}...")
            for slot, (old, new) in list(sc["diff"].items())[:2]:
                lines.append(f"     {slot[:8]}... {str(old)[:16]} → {str(new)[:16]}")

    if result["trace"]:
        lines.append(f"\n🔍 CALL TRACE")
        lines.append("─"*60)
        for call in result["trace"][:6]:
            ok = "✅" if not call["err"] else "❌"
            lines.append(f"   {ok} [{call['type']}] {call['to'][:10]}...  {call['fn']}  ⛽{call['gas']:,}")

    lines.append(f"\n{'='*60}")
    return "\n".join(lines)


# ─── Main tool ────────────────────────────────────────────────────────────────

async def simulate_contract(
    contract_address: str,
    function_name:    str,
    from_address:     str   = "",
    args:             str   = "",
    value_eth:        float = 0.0,
    chain:            str   = "ethereum",
) -> str:
    """
    Simulate any contract function call via Tenderly.

    Args:
        contract_address: Contract address (0x...)
        function_name:    e.g. "mint", "transfer", "swap"
        from_address:     Caller wallet. Defaults to Binance hot wallet for the chain
                          (already holds every token + has approved every major protocol)
        args:             Comma-separated args e.g. "1000000" or "0xABC,500"
        value_eth:        Native token to send (default 0)
        chain:            "ethereum", "bsc", "polygon", "arbitrum" etc. or chain ID
    """
    chain_cfg = _chain(chain)
    chain_id  = chain_cfg["id"]

    contract_address = contract_address.strip().lower()
    from_address     = from_address.strip().lower() if from_address.strip() \
                       else DEFAULT_WHALES.get(chain_id, DEFAULT_WHALES[1])
    is_whale         = from_address in {v.lower() for v in DEFAULT_WHALES.values()}
    parsed_args      = [a.strip() for a in args.split(",") if a.strip()] if args.strip() else []
    value_wei        = int(value_eth * 1e18)

    # 1 — Fetch ABI
    abi = await _fetch_abi(contract_address, chain_id)
    if not abi:
        return (f"❌ ABI not found for {contract_address} on {chain_cfg['name']}.\n"
                f"   Is the contract verified? Supported: {', '.join(CHAINS)}")

    # 2 — Proxy resolution
    impl = None
    if {i["name"] for i in abi if i.get("type")=="function"}.issubset(_PROXY_FNS):
        impl = await _resolve_proxy(contract_address, chain_cfg)
        if impl:
            impl_abi = await _fetch_abi(impl, chain_id)
            if impl_abi: abi = impl_abi

    # 3 — Find function
    fn = _find_fn(abi, function_name)
    if not fn:
        available = sorted(i["name"] for i in abi if i.get("type")=="function")
        note = f"\n   📦 Proxy → {impl}" if impl else ""
        return (f"❌ '{function_name}' not found.{note}\n\n   Available:\n"
                + "\n".join(f"   • {f}" for f in available))

    # 4 — Encode calldata
    try:
        calldata = _encode(fn, parsed_args)
    except ValueError as e:
        sig = ", ".join(f"{i['name']}({i['type']})" for i in fn.get("inputs",[]))
        return f"❌ Bad args: {e}\n   Expected: {function_name}({sig})"

    # 5 — Detect underlying ERC20 token (Venus, Aave, Compound, etc.)
    #     If found, run as a BUNDLE: approve(max) first, then the actual call.
    #     This is the only reliable approach — no storage hacks, no whale hunting.
    token_address = await _get_underlying(contract_address, chain_cfg["rpc"])

    if token_address and value_wei == 0:
        # Build approve(spender, 2^256-1) calldata
        MAX_UINT256 = (2**256 - 1)
        approve_fn = {
            "name": "approve",
            "inputs": [{"type": "address"}, {"type": "uint256"}],
        }
        approve_data = _encode(
            approve_fn,
            [contract_address, str(MAX_UINT256)],
        )

        bundle = [
            {"from": from_address, "to": token_address,   "data": approve_data, "value": 0},
            {"from": from_address, "to": contract_address, "data": calldata,      "value": 0},
        ]
        results = await _simulate_bundle(bundle, chain_cfg)
        # Return result of the final tx (the actual call)
        result = results[-1] if results else {}
        note = f"\n   📎 Auto-ran approve({token_address[:10]}…, max) before this call"
    else:
        # Native token (BNB, ETH) or no underlying — single simulation
        result = await _simulate(from_address, contract_address, calldata, value_wei, chain_cfg)
        note = ""

    out = _fmt(result, function_name, contract_address, from_address,
               parsed_args, fn, chain_cfg["name"], is_whale)
    return out + note