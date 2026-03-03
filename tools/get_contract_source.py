"""
Tool: get_contract_source
Gets GitHub repo + source code for any verified Ethereum contract.
No external file dependencies — fully self-contained.
"""

import httpx
import os
import re


ETHERSCAN_V2  = "https://api.etherscan.io/v2/api"
GITHUB_SEARCH = "https://api.github.com/search/code"
CHAIN_ID      = 1


# ── Fetch verified source from Etherscan ────────────────────────────

async def _get_etherscan_source(address: str) -> dict | None:
    api_key = os.getenv("ETHERSCAN_API_KEY", "")
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.get(ETHERSCAN_V2, params={
            "module":   "contract",
            "action":   "getsourcecode",
            "address":  address,
            "apikey":   api_key,
            "chainid":  CHAIN_ID,
        })
        r.raise_for_status()
        data = r.json()

    result = data.get("result", [{}])[0]
    source = result.get("SourceCode", "")
    if not source:
        return None

    return {
        "name":     result.get("ContractName", "Unknown"),
        "compiler": result.get("CompilerVersion", "unknown"),
        "license":  result.get("LicenseType", ""),
        "source":   source,
    }


# ── Extract GitHub URL from source comments ─────────────────────────

def _extract_github_url(source: str) -> str | None:
    matches = re.findall(r'github\.com/([a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+)', source)
    for match in matches:
        clean = match.rstrip("/").replace(".git", "").split("/")[:2]
        if len(clean) == 2:
            return f"{clean[0]}/{clean[1]}"
    return None


# ── Search GitHub for the contract ──────────────────────────────────

async def _search_github(contract_name: str) -> str | None:
    token = os.getenv("GITHUB_API_KEY", "")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(GITHUB_SEARCH, headers=headers, params={
            "q":        f"contract {contract_name} language:Solidity",
            "per_page": 3,
        })
        if r.status_code != 200:
            return None
        items = r.json().get("items", [])

    for item in items:
        repo = item.get("repository", {})
        full_name = repo.get("full_name", "")
        if full_name:
            return full_name  # e.g. "Uniswap/v2-core"

    return None


# ── Find .sol file in repo ───────────────────────────────────────────

async def _find_file_in_repo(owner_repo: str, contract_name: str) -> dict | None:
    token = os.getenv("GITHUB_API_KEY", "")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    owner, repo = owner_repo.split("/", 1)

    # Get default branch
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(
            f"https://api.github.com/repos/{owner}/{repo}",
            headers=headers
        )
        if r.status_code != 200:
            return None
        branch = r.json().get("default_branch", "main")

        # Get file tree
        r2 = await client.get(
            f"https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}",
            headers=headers,
            params={"recursive": "1"}
        )
        if r2.status_code != 200:
            return None
        tree = r2.json().get("tree", [])

    sol_files = [f["path"] for f in tree if f["path"].endswith(".sol")]

    # Rank: exact name match first, then partial
    exact   = [f for f in sol_files if f.split("/")[-1] == f"{contract_name}.sol"]
    partial = [f for f in sol_files if contract_name.lower() in f.lower() and f not in exact]
    ranked  = exact + partial + [f for f in sol_files if f not in exact + partial]

    if not ranked:
        return None

    best = ranked[0]
    return {
        "path":     best,
        "branch":   branch,
        "file_url": f"https://github.com/{owner_repo}/blob/{branch}/{best}",
        "raw_url":  f"https://raw.githubusercontent.com/{owner_repo}/{branch}/{best}",
    }


# ── Fetch raw file from GitHub ───────────────────────────────────────

async def _fetch_raw_file(raw_url: str) -> str | None:
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(raw_url)
            if r.status_code == 200:
                return r.text
    except Exception:
        pass
    return None


# ── Main Tool ────────────────────────────────────────────────────────

async def get_contract_source(address: str) -> str:
    """
    Get GitHub repo and source code for a verified Ethereum contract.

    Args:
        address: Ethereum contract address (0x...)
    """
    address = address.strip().lower()

    # Step 1 — Check Etherscan
    source_info = await _get_etherscan_source(address)
    if not source_info:
        return (
            f"❌ Contract not verified on Etherscan.\n"
            f"   Address: {address}"
        )

    contract_name = source_info["name"]
    compiler      = source_info["compiler"]
    source_code   = source_info["source"]

    # Step 2 — Find GitHub repo
    # Try extracting from source comments first, then GitHub search
    owner_repo = _extract_github_url(source_code)
    if not owner_repo:
        owner_repo = await _search_github(contract_name)

    if not owner_repo:
        return (
            f"✅ {contract_name}  |  {compiler}\n"
            f"   Etherscan : https://etherscan.io/address/{address}#code\n\n"
            f"⚠️  GitHub repo not found.\n\n"
            f"--- Source from Etherscan ---\n"
            f"{source_code[:3000]}{'...' if len(source_code) > 3000 else ''}"
        )

    # Step 3 — Find exact .sol file
    file_info = await _find_file_in_repo(owner_repo, contract_name)

    if not file_info:
        return (
            f"✅ {contract_name}  |  {compiler}\n"
            f"   Etherscan : https://etherscan.io/address/{address}#code\n"
            f"   GitHub    : https://github.com/{owner_repo}\n\n"
            f"⚠️  Could not locate exact .sol file in repo.\n"
            f"   Browse: https://github.com/{owner_repo}"
        )

    # Step 4 — Fetch source from GitHub
    github_source = await _fetch_raw_file(file_info["raw_url"])
    final_source  = github_source or source_code  # fallback to Etherscan source

    return (
        f"✅ {contract_name}  |  {compiler}\n"
        f"   Etherscan : https://etherscan.io/address/{address}#code\n"
        f"   Repo      : https://github.com/{owner_repo}\n"
        f"   File      : {file_info['file_url']}\n\n"
        f"{'─' * 60}\n"
        f"{final_source}"
    )