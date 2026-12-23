#!/usr/bin/env python3
"""
LitVM TCG Oracle — MCP Server
==============================
The first Model Context Protocol server for the LitecoinVM ecosystem.

Provides AI agents with direct access to:
  • 446,000+ trading card prices across 25+ games
  • On-chain Merkle proof verification on LiteForge (Chain ID 4441)
  • Calibrated conformal risk forecasts — honest VaR + Safe-Hold/Momentum grades
  • Provably-fair Monte Carlo price simulation (Merton/GBM, opt-in)
  • Live oracle contract status via the LiteForge RPC

Architecture:
  ┌──────────────┐     HTTPS      ┌──────────────────────┐
  │  AI Agent    │ ──────────────►│  TCG Price Oracle    │
  │  (Claude,    │   MCP/stdio    │  REST API (Mac Mini) │
  │   GPT,       │◄──────────────│  oracle.the-         │
  │   Cursor)    │                │  undesirables.com    │
  └──────┬───────┘                └──────────────────────┘
         │                                   │
         │  RPC (read-only)                  │  Daily pipeline
         ▼                                   ▼
  ┌──────────────┐                ┌──────────────────────┐
  │  LiteForge   │                │  SQLite Database     │
  │  Chain 4441  │                │  446K products       │
  │  Merkle +    │◄───────────────│  26.9M price rows    │
  │  V2 Oracle   │   On-chain TX  │  FTS5 search index   │
  └──────────────┘                └──────────────────────┘

Install:
    pip install litvm-tcg-oracle

Claude Desktop config (~/.claude/claude_desktop_config.json):
    {
      "mcpServers": {
        "litvm-tcg-oracle": {
          "command": "litvm-tcg-oracle"
        }
      }
    }

License: BUSL-1.1
Built by The Undesirables LLC — the first oracle on LitecoinVM.
"""

import json
import logging
import os
import sys
from typing import Optional

from fastmcp import FastMCP

from litvm_tcg_oracle import __version__
from litvm_tcg_oracle.client import OracleClient
from litvm_tcg_oracle.chain import get_oracle_status, CHAIN_ID, BLOCK_EXPLORER
from litvm_tcg_oracle.simulate import simulate

# ── Logging (stderr only — never corrupt MCP JSON-RPC on stdout) ──
logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger("litvm-tcg-oracle")

# ── Initialize MCP Server ────────────────────────────────────

mcp = FastMCP(
    "LitVM TCG Oracle",
    website_url="https://litvm.the-undesirables.com",
    instructions=(
        "TCG Price Oracle for the LitecoinVM ecosystem — 16 tools, all free. "
        "Search 456K+ trading card products across 25+ games. USD prices are currently "
        "FROZEN at their last good date (every response carries it); a Japanese-print "
        "panel of 364K cards refreshes daily, 167K of them with both an ask and a "
        "dealer buyback bid. "
        "get real-time market prices, pull a calibrated conformal risk forecast for "
        "any card — honest VaR with Safe-Hold and Momentum letter grades — verify "
        "prices on-chain via Merkle proofs on LiteForge (Chain ID 4441), and run "
        "provably-fair Monte Carlo simulations (Merton/GBM) calibrated from 26.9M+ "
        "real price observations. "
        "Default forecasting is conformal (distribution-free, deterministic, honest "
        "VaR); Monte Carlo is an opt-in stochastic view. "
        "All actively-priced products are cryptographically committed to a daily "
        "Merkle root on the LitecoinVM blockchain — every price can be independently "
        "verified on-chain without trusting this server. "
        "Note: ~157K products in the catalog have no price history (tokens, promos, "
        "bundles, foreign-market-only items). These are searchable but not in the "
        "Merkle tree. "
        "Beyond prices: graded-slab Merkle proofs (GradedPriceOracle, Chain 4441), "
        "the 4,444-soul fantasy league whose weekly lineups are committed to the "
        "PredictionRegistry on LiteForge before games score, a public 30-day "
        "accuracy scorecard (verify before trusting), graded-slab loan-terms "
        "previews, daily sports boards over on-chain-committed stat panels, and "
        "the cert-verified slab census. "
        "Built by The Undesirables LLC — the first and only oracle on LitecoinVM."
    ),
    version=__version__,
)

# Shared API client
client = OracleClient()


# ═══════════════════════════════════════════════════════════════
# TOOL 1: search_cards
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def search_cards(
    query: str,
    game: Optional[str] = None,
    limit: int = 10,
) -> str:
    """FROZEN INPUTS since 2026-09-07: the USD price series stopped, so this is
    computed from the last published prices; responses carry usd_panel
    {frozen: true, as_of}. Say "last published", never "today".
    Search 446K+ trading card products by name using full-text search.

    The catalog contains 446K products total — 284K are actively priced
    with current market data. ~157K are catalog-only entries (tokens,
    promos, bundles) with no price history.
    Disney Lorcana, Flesh & Blood, Dragon Ball Super, Digimon, Star Wars,
    Union Arena, MetaZoo, Cardfight Vanguard, and My Hero Academia.

    Returns product IDs (needed for get_price and get_merkle_proof),
    card names, games, and the last published USD prices. The USD feed stopped on
    2026-09-07: usd_panel in the answer says so, so never call these prices current.

    Args:
        query: Search term (e.g. "charizard base set", "black lotus", "luffy")
        game: Optional game filter (e.g. "Pokemon", "Magic", "Yu-Gi-Oh")
        limit: Number of results (1-50, default 10)
    """
    limit = max(1, min(limit, 50))
    result = client.search(query, game=game, limit=limit)

    if "error" in result:
        return json.dumps(result, indent=2)

    # Normalize response — the API wraps data differently based on version
    data = result.get("data", result)
    raw_results = data.get("results", [])

    output = {
        "query": query,
        "game_filter": game,
        "total_matches": data.get("total", len(raw_results)),
        "results": [_normalize_card(r) for r in raw_results],
        "usd_panel": result.get("usd_panel"),
        "source": "TCG Price Oracle — oracle.the-undesirables.com",
        "chain": f"LiteForge (Chain ID {CHAIN_ID})",
        "note": "Use product_id with get_price() or get_merkle_proof() for detailed data.",
    }
    return json.dumps(output, indent=2)


# ═══════════════════════════════════════════════════════════════
# TOOL 2: get_price
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def get_price(
    card_name: Optional[str] = None,
    product_id: Optional[int] = None,
    days: int = 30,
) -> str:
    """FROZEN INPUTS since 2026-09-07: the USD price series stopped, so this is
    computed from the last published prices; responses carry usd_panel
    {frozen: true, as_of}. Say "last published", never "today".
    Get the last published market price and historical price data for a trading card.

    Provide either a card name (fuzzy search) or a TCGPlayer product ID.
    Returns the last published market price with its date (latest_date), the low
    (buy-it-now) price, and daily price history for the requested time window.

    The price history is what powers the Monte Carlo simulation — it's
    the same data used to calibrate drift and volatility parameters.

    Args:
        card_name: Card name to search (e.g. "Charizard Base Set Holo")
        product_id: TCGPlayer product ID for exact lookup (e.g. 98580)
        days: Days of price history to include (1-365, default 30)
    """
    if not card_name and not product_id:
        return json.dumps({"error": "Provide either card_name or product_id"})

    days = max(1, min(days, 365))

    # Resolve card name to product_id if needed
    if card_name and not product_id:
        card = client.resolve_card(card_name)
        if not card:
            return json.dumps({"error": f"No card found matching '{card_name}'"})
        product_id = card.get("product_id", card.get("productId"))

    # Try the dedicated price endpoint
    price_result = client.get_price(product_id=product_id, days=days)

    if "error" not in price_result:
        return json.dumps(price_result, indent=2)

    # Fallback: return search data if the price endpoint isn't available yet
    logger.warning(f"/api/v1/price returned error, falling back to search data")
    search_result = client.search(card_name or str(product_id), limit=1)
    results = search_result.get("data", search_result).get("results", [])
    card = results[0] if results else None

    if card:
        return json.dumps({
            **_normalize_card(card),
            "days_requested": days,
            "price_history": [],
            "usd_panel": search_result.get("usd_panel"),
            "note": (
                "The price endpoint did not answer, so this is the last published "
                "price from the search index, without its history. usd_panel says "
                "how old it is."
            ),
        }, indent=2)

    return json.dumps({"error": f"Card not found (product_id={product_id})"})


# ═══════════════════════════════════════════════════════════════
# TOOL 3: get_merkle_proof
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def get_merkle_proof(product_id: int) -> str:
    """Get a Merkle proof for on-chain price verification on LitecoinVM.

    WHY THIS MATTERS FOR AI AGENTS:
    Regular API prices require trusting the server. Merkle proofs let you
    VERIFY the price on-chain without trusting anyone. The proof is a
    cryptographic guarantee that this exact price was committed to the
    LitecoinVM blockchain by the oracle operator.

    The TCG Price Oracle commits 284K actively-priced products to a
    single Merkle root on LiteForge daily. This tool returns the proof
    array that can be submitted to the MerklePriceOracle smart contract
    to trustlessly verify any card's price.

    NOTE: Only actively-priced products (market_price > 0) are included
    in the Merkle tree. Zero-price catalog entries cannot be proven.

    Verification flow:
      1. Call this tool with a product_id → get proof + leaf data
      2. Call MerklePriceOracle.verifyPrice() on LiteForge with the proof
      3. Contract verifies the leaf against the committed root
      4. Returns true only if the price matches exactly

    Leaf encoding (matches Solidity):
      keccak256(bytes.concat(keccak256(abi.encode(
        productId, categoryId, name, marketPrice, lowPrice
      ))))

    Standard: OpenZeppelin MerkleProof (double-hash, sorted pairs)

    Args:
        product_id: TCGPlayer product ID (e.g. 98580 for Shadowless Charizard)
    """
    result = client.merkle_proof(product_id)

    if "error" in result:
        return json.dumps({
            **result,
            "hint": (
                "The Merkle proof endpoint may not be deployed yet. "
                "This requires the /api/v1/merkle/proof route on the oracle server."
            ),
        }, indent=2)

    data = result.get("data", result)

    output = {
        "product_id": product_id,
        "proof": data.get("proof", []),
        "root": data.get("root"),
        "leaf_data": data.get("leaf_data"),
        "total_products": data.get("total_products"),
        "data_date": data.get("data_date"),
        "verification": {
            "chain": f"LiteForge Testnet (Chain ID {CHAIN_ID})",
            "explorer": BLOCK_EXPLORER,
            "contract": "MerklePriceOracle",
            "function": (
                "verifyPrice(uint256 productId, uint16 categoryId, "
                "string name, uint256 marketPrice, uint256 lowPrice, "
                "bytes32[] proof)"
            ),
            "standard": "OpenZeppelin MerkleProof (double-hash, sorted pairs)",
            "encoding": (
                "Leaf = keccak256(bytes.concat(keccak256(abi.encode("
                "productId, categoryId, name, marketPrice, lowPrice))))"
            ),
        },
        "why_this_matters": (
            "This proof lets you verify the price ON-CHAIN without trusting "
            "this API server. Submit the proof to the smart contract on "
            "LiteForge and it will cryptographically confirm the price."
        ),
    }
    return json.dumps(output, indent=2)


# ═══════════════════════════════════════════════════════════════
# TOOL 4: get_oracle_status
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def oracle_status() -> str:
    """Get live status of the TCG Price Oracle on LitecoinVM.

    Reads DIRECTLY from the LiteForge blockchain (Chain ID 4441) via
    the LiteForge RPC endpoint — this is NOT cached data, it's a live
    on-chain read at the moment you call it.

    Returns:
      • MerklePriceOracle: current root, total products, freshness, update count
      • TCGPriceOracleV2: total TWAP updates, last update timestamp
      • Network: connection status, chain ID, RPC URL, explorer link
      • Database: card count, price rows, latest data date (from API)

    No arguments required.
    """
    # On-chain data from LitecoinVM
    chain_status = get_oracle_status()

    # Off-chain database stats from the API
    health = client.health()

    output = {**chain_status}
    if "error" not in health:
        output["database"] = {
            "status": health.get("status"),
            "api_url": client.base_url,
        }
        # Include any stats the health endpoint provides
        for key in ["cards", "total_cards", "price_rows", "total_prices", "latest_date"]:
            if key in health:
                output["database"][key] = health[key]

    return json.dumps(output, indent=2, default=str)


# ═══════════════════════════════════════════════════════════════
# TOOL 5: get_forecast (conformal — honest default)  ·  TOOL 6: simulate_price (Monte Carlo, opt-in)
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def get_forecast(card_name: str) -> str:
    """FROZEN INPUTS since 2026-09-07: the USD price series stopped, so this is
    computed from the last published prices; responses carry usd_panel
    {frozen: true, as_of}. Say "last published", never "today".
    Get the calibrated conformal risk forecast for a trading card.

    This is the recommended, honest default forecast — distribution-free,
    deterministic, and never-under-protective. Unlike a Monte Carlo
    simulation it makes NO distributional assumption: the bands are
    calibrated on real cross-card price history, so the stated risk is
    honest out-of-sample (a "5% VaR" means a ~5% loss happens about 5%
    of the time). Each card also gets two plain-English letter grades.

    Returns the agent-complete forecast:
      • price, as_of, regime (calm / normal / jumpy)
      • point estimate, expected 30-day move (move_pct), prob_up
      • 50% / 90% bands, VaR 95 / 99
      • safe_hold grade (A+..F — downside / capital preservation)
      • momentum grade (A+..F, or "NA" on a recent drift spike)
      • plain_english — a one-line human read

    For an opt-in stochastic Monte Carlo view (Merton/GBM), use
    simulate_price instead.

    Args:
        card_name: Card to forecast (e.g. "Charizard Base Set Holo")
    """
    card = client.resolve_card(card_name)
    if not card:
        return json.dumps({"error": f"No card found matching '{card_name}'"})

    normalized = _normalize_card(card)
    product_id = normalized.get("product_id")
    if not product_id:
        return json.dumps({
            "error": f"No product_id resolved for '{card_name}'",
            "card": normalized,
        })

    return json.dumps(client.forecast(product_id), indent=2)


@mcp.tool()
def simulate_price(
    card_name: str,
    days: int = 30,
    model: str = "merton",
    simulations: int = 10000,
) -> str:
    """FROZEN INPUTS since 2026-09-07: the USD price series stopped, so this is
    computed from the last published prices; responses carry usd_panel
    {frozen: true, as_of}. Say "last published", never "today".
    Run a Monte Carlo price simulation for a trading card (opt-in).

    For the honest DEFAULT forecast — conformal VaR + Safe-Hold/Momentum
    grades — use get_forecast. This tool is the stochastic Monte Carlo
    alternative (Merton/GBM).

    HOW THE MATH WORKS:
    This is NOT fake data. The simulation calibrates parameters from REAL
    market prices stored in the oracle database (26.9M+ price observations):

      1. Look up the card → get product_id via FTS5 search
      2. Pull up to 365 days of daily price history
      3. Resample to weekly buckets for stable drift estimates
      4. Compute annualized drift (μ) and volatility (σ)
      5. Detect price jumps via 2σ threshold on time-scaled returns
      6. Run 10,000+ vectorized numpy simulation paths
      7. Return percentile forecast bands + risk metrics

    If insufficient price history exists (<5 data points), conservative
    TCG market priors are used (3% drift, 40% vol) and clearly labeled
    as "default_tcg_priors" in the response.

    MODELS:
      • "gbm" — Geometric Brownian Motion: dS = μ·S·dt + σ·S·dW
        Standard log-normal diffusion (foundation of Black-Scholes).

      • "merton" — Merton Jump-Diffusion (default):
        dS = (μ − λk)·S·dt + σ·S·dW + J·S·dN
        Adds Poisson-driven price jumps to capture sudden events
        (buyouts, influencer hype, ban lists, reprints).

    RISK METRICS:
      • VaR 95%: "There is a 5% chance the price drops below $X"
      • CVaR 95% (Expected Shortfall): "If that tail event occurs,
        the average loss lands at $Y"

    Args:
        card_name: Card to simulate (e.g. "Charizard Base Set Holo")
        days: Forecast horizon in days (1-365, default 30)
        model: "gbm" or "merton" (default "merton")
        simulations: Number of Monte Carlo paths (100-50000, default 10000)
    """
    # Resolve the card
    card = client.resolve_card(card_name)
    if not card:
        return json.dumps({"error": f"No card found matching '{card_name}'"})

    normalized = _normalize_card(card)
    current_price = normalized.get("market_price", 0)

    if not current_price or current_price <= 0:
        return json.dumps({
            "error": f"No price data available for '{card_name}'",
            "card": normalized,
        })

    # Try to get price history for calibration
    price_history = None
    product_id = normalized.get("product_id")
    if product_id:
        price_result = client.get_price(product_id=product_id, days=365)
        if "error" not in price_result:
            data = price_result.get("data", price_result)
            price_history = data.get("price_history", data.get("history", []))

    # Clamp inputs
    days = max(1, min(days, 365))
    simulations = max(100, min(simulations, 50000))
    model = model if model in ("gbm", "merton") else "merton"

    sim_result = simulate(
        card_name=normalized.get("name", card_name),
        current_price=current_price,
        days=days,
        model=model,
        simulations=simulations,
        price_history=price_history,
    )

    # Add product context
    sim_result["product_id"] = product_id
    sim_result["game"] = normalized.get("game", "")

    return json.dumps(sim_result, indent=2)


# ═══════════════════════════════════════════════════════════════
# TOOL 6: get_market_snapshot
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def get_market_snapshot(
    game: str = "Pokemon",
    limit: int = 25,
) -> str:
    """SUSPENDED 2026-09-12: the USD price panel behind /api/v1/market froze on
    2026-09-07. The oracle answers {"status": "suspended"} with the reason and
    live alternatives (no charge). Prefer get_sports_board, get_loan_terms_preview
    (graded slabs, live) or get_census_summary.
    Get a market overview — top trading cards sorted by value.

    Returns the highest-value cards for a specific game with current
    market prices and low (buy-it-now) prices.

    Games: Pokemon, Magic, Yu-Gi-Oh, One Piece, Disney Lorcana,
    Flesh and Blood, Dragon Ball Super, Digimon, Star Wars,
    Union Arena, MetaZoo, Cardfight Vanguard, My Hero Academia.

    Args:
        game: Game name (default "Pokemon")
        limit: Number of cards to return (1-50, default 25)
    """
    limit = max(1, min(limit, 50))
    result = client.market_snapshot(game=game, limit=limit)

    if "error" in result:
        return json.dumps(result, indent=2)

    return json.dumps(result, indent=2)


# ═══════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════

def _normalize_card(card: dict) -> dict:
    """Normalize card data from different API response formats.
    
    The API has evolved over time and field names vary between
    versions (camelCase vs snake_case). This ensures consistent output.
    """
    return {
        "product_id": card.get("product_id", card.get("productId")),
        "name": card.get("name", card.get("cleanName", card.get("clean_name", ""))),
        "game": card.get("game", card.get("categoryName", card.get("category_name", ""))),
        # the oracle sends market_price_usd (2026-09+); older shapes kept as fallbacks
        "market_price": card.get("market_price_usd", card.get("market_price", card.get("marketPrice"))),
        "low_price": card.get("low_price", card.get("lowPrice")),
        "set": card.get("set", card.get("set_name", card.get("groupName", ""))),
        "image_url": card.get("image_url"),
    }


@mcp.tool()
def get_graded_proof(product_id: int, grade: str = "PSA 10") -> str:
    """Merkle proof for a GRADED-slab price on the GradedPriceOracle contract
    (LiteForge, Chain 4441). The graded price tree is committed on-chain
    daily — this proof lets any agent verify a slab price trustlessly, the
    same way get_merkle_proof verifies raw-card prices. Grades like
    'PSA 10', 'PSA 9', 'BGS 9.5'."""
    return json.dumps(client._get("/api/v1/graded/proof",
                                  {"product_id": product_id, "grade": grade}))


@mcp.tool()
def get_fantasy_league(token_id: int = 0) -> str:
    """The Undesirables fantasy league on LitecoinVM: 4,444 AI personalities
    draft weekly fantasy lineups over the oracle's calibrated sports forecasts.
    Every lineup is merkle-committed to the PredictionRegistry on LiteForge
    (stream fantasy_souls) BEFORE games score. No token_id: league feed with
    standings and the week's commit txs. With token_id: that soul's lineup,
    personality traits, and drafting strategy."""
    if token_id:
        return json.dumps(client._get(f"/api/v1/fantasy/soul/{int(token_id)}"))
    return json.dumps(client._get("/api/v1/fantasy/league"))


@mcp.tool()
def get_oracle_scorecard() -> str:
    """The oracle's public accuracy record — verify before trusting. Rolling
    30-day coverage on matured forecasts (recent: 90% bands covered 93%+
    across 181K+ graded predictions), the souls' scored track record, and
    the blind slab study. Every scored prediction was committed to LiteForge
    + Base before its outcome existed, so the table cannot be curated."""
    return json.dumps(client._get("/api/v1/accuracy"))


@mcp.tool()
def get_loan_terms_preview(product_id: int, term_days: int = 30, grade: str = "") -> str:
    """FREE worked derivation of GRADED-SLAB lending terms (v2, 2026-09-12): live
    slab value (realized sales > delisting-inferred sales > ask median x 0.85)
    -> historical 99% tail of the underlying card -> liquidation buffer ->
    census liquidity cap -> max LTV, six steps shown. grade e.g. "PSA 10";
    omitted = the slab's deepest-census grade. term_days: 7, 14 or 30. Only
    free-board slabs (top 250 by census depth) return the derivation; others
    404 with a pointer to the full quote at /api/v1/loan-terms (free since
    2026-10-02, when pay-per-call was paused; ~1,100 rated slabs).
    Raw-card quotes are no longer issued (USD level frozen 2026-09-07).
    Informational only — not financial advice."""
    td = int(term_days) if int(term_days) in (7, 14, 30) else 30
    params = {"term_days": td}
    if grade:
        params["grade"] = grade
    return json.dumps(client._get(f"/api/v1/loan-terms/preview/{int(product_id)}", params))


@mcp.tool()
def get_sports_board(league: str = "", limit: int = 10) -> str:
    """Daily sports movers — hot, high-volume players per live league with
    calibrated 7-day forecast context. The underlying stat panels are
    merkle-committed daily to SportsStatsRegistryV2 on LiteForge + Base.
    Off-season leagues report dormant instead of serving frozen numbers."""
    params = {"limit": max(1, min(int(limit), 50))}
    if league:
        params["league"] = str(league).strip().lower()
    return json.dumps(client._get("/api/v1/sports/board", params))


@mcp.tool()
def get_census_summary() -> str:
    """Observed graded-slab census totals: how many PSA/BGS/CGC/TAG slabs
    the oracle tracks circulating on the open market (cert-verified; a
    census of what is listed and pressing on price — NOT a pop report).
    Census leaves are committed on-chain daily."""
    return json.dumps(client._get("/api/v1/census/summary"))


@mcp.tool()
def get_jp_summary() -> str:
    """The JAPANESE card market today as numbers — no card names or prices:
    cards priced this morning (365K+ across 24 games, ~167K with BOTH an ask and
    a dealer buyback bid), the bid as a share of ask per price band (a bulk floor
    under ~¥300, a real quote above), per-game depth, how much of the board moved
    since yesterday and a week ago, and the day's Merkle root with both chain
    txs. FREE. The Japanese panel is LIVE while the USD panel is frozen. Per-card
    is https://oracle.the-undesirables.com/jp/card/{game}/{set_code}/{card_id}
    (one card per request; there is deliberately no listing route)."""
    return json.dumps(client._get("/api/v1/jp/summary"))


@mcp.tool()
def get_graded_asks(product_id: int) -> str:
    """Graded-slab ASKING prices for one card — PSA/BGS/CGC medians by grade
    with listing counts, low/high, as-of per grade and the explicit price_basis
    (eBay asks, not sold prices). FREE, daily, merkle-committed on
    GradedPriceOracle. The LIVE value layer while the USD raw-card panel is
    frozen, and the basis of the graded-slab loan terms."""
    return json.dumps(client._get("/api/v1/graded", {"product_id": int(product_id)}))


@mcp.tool()
def get_loan_universe(limit: int = 50, tier: str = "", free_board_only: bool = False,
                      min_value_usd: float = 0.0) -> str:
    """The graded slabs the Loan-Terms Oracle will quote, best collateral first:
    grade, live ask median, census depth, liquidity tier, rank and a free_board
    flag (the top 250 by census depth carry a free derivation via
    get_loan_terms_preview). FREE. v2: graded slabs only — raw-card quotes
    stopped when the USD level froze 2026-09-07.

    Returns a PAGE, not the whole book: the full universe is ~1,400 slabs and
    serialises to ~865 KB, which would swamp an agent's context in one call.
    `total_matching` and `returned` say what you are holding.

    limit           rows to return (default 50, max 500)
    tier            'deep' | 'moderate' | 'thin' | 'illiquid'
    free_board_only True to keep only slabs with a free worked derivation
    min_value_usd   drop slabs whose ask median is below this (0 = no floor)
    """
    d = client._get("/api/v1/loan-terms/universe")
    if not isinstance(d, dict) or "cards" not in d:
        return json.dumps(d)
    cards = d.get("cards") or []
    t = str(tier).strip().lower()
    if t:
        cards = [c for c in cards if str(c.get("liquidity_tier", "")).lower() == t]
    if free_board_only:
        cards = [c for c in cards if c.get("free_board")]
    if min_value_usd:
        cards = [c for c in cards if (c.get("ask_median_usd") or 0) >= float(min_value_usd)]
    matching = len(cards)
    n = max(1, min(int(limit), 500))
    d["cards"] = cards[:n]
    d["returned"] = len(d["cards"])
    d["total_matching"] = matching
    d["filters"] = {"tier": t or None, "free_board_only": free_board_only,
                    "min_value_usd": min_value_usd or None, "limit": n}
    d["paging_note"] = (
        f"showing {len(d['cards'])} of {matching} matching slabs (universe total {d.get('total')}). "
        "Narrow with tier / free_board_only / min_value_usd, or raise limit (max 500). "
        "The full universe is ~865 KB and is deliberately not returned in one call.")
    return json.dumps(d)


# ═══════════════════════════════════════════════════════════════
# Entrypoint
# ═══════════════════════════════════════════════════════════════

def main():
    """Run the MCP server. Default transport is stdio (pip/uvx users);
    set LITVM_MCP_TRANSPORT=http (+ LITVM_MCP_PORT / LITVM_MCP_HOST) to
    serve streamable HTTP for hosted deployments and directories."""
    transport = os.getenv("LITVM_MCP_TRANSPORT", "stdio")
    logger.info(
        f"LitVM TCG Oracle MCP Server v{__version__} starting "
        f"(API: {client.base_url}, transport: {transport})"
    )
    if transport == "stdio":
        mcp.run()
    else:
        # Hosted HTTP: serve MCP at /mcp, but greet BROWSERS (no
        # text/event-stream Accept) with a landing page carrying social
        # tags — a shared link unfurls instead of showing a protocol error.
        import uvicorn
        inner = mcp.http_app(path="/mcp")
        _LANDING = (
            "<!doctype html><html><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>LitVM TCG Oracle — MCP Server</title>"
            "<meta property='og:title' content='LitVM TCG Oracle — the first MCP server for the LitecoinVM ecosystem'>"
            "<meta property='og:description' content='16 free tools for any AI agent: 456K+ products with Merkle proofs on LiteForge (Chain 4441; USD prices frozen 2026-09-07), a daily Japanese-print panel with dealer buyback bids, calibrated forecasts with a public accuracy scorecard, graded-slab proofs and the 4,444-soul fantasy league.'>"
            "<meta property='og:image' content='https://oracle.the-undesirables.com/static/og_litvm.png'>"
            "<meta property='og:image:width' content='1200'><meta property='og:image:height' content='630'>"
            "<meta name='twitter:card' content='summary_large_image'>"
            "<meta name='twitter:image' content='https://oracle.the-undesirables.com/static/og_litvm.png'>"
            "<style>body{background:#0a0d13;color:#e6edf3;font:16px/1.65 ui-monospace,Menlo,monospace;"
            "max-width:46rem;margin:6vh auto;padding:0 1.25rem}h1{font-size:1.5rem;"
            "background:linear-gradient(90deg,#3fb950,#58a6ff,#bc8cff);-webkit-background-clip:text;"
            "background-clip:text;-webkit-text-fill-color:transparent}code,pre{background:#141922;"
            "border:1px solid #2a3140;border-radius:6px}code{padding:.15em .4em}pre{padding:1rem;"
            "overflow-x:auto}a{color:#58a6ff}.n{color:#8b949e}</style></head><body>"
            "<h1>🍄 LitVM TCG Oracle — MCP endpoint</h1>"
            "<p>This URL speaks the <a href='https://modelcontextprotocol.io'>Model Context Protocol</a> "
            "to AI agents — the first MCP server for the LitecoinVM ecosystem. "
            "<b>16 tools, all free, no keys:</b> 456K+ products with on-chain Merkle proofs (USD prices frozen 2026-09-07 — dated in-band; Japanese + graded panels refresh daily) "
            "(raw and graded slabs) on LiteForge Chain 4441, calibrated forecasts (frozen USD inputs) with a "
            "<a href='https://oracle.the-undesirables.com/api/v1/accuracy'>public accuracy scorecard</a>, "
            "graded-slab loan previews, sports boards, the slab census, and the "
            "<a href='https://oracle.the-undesirables.com/fantasy'>4,444-soul fantasy league</a>.</p>"
            "<p>Point any MCP client here:</p><pre>https://litvm.the-undesirables.com/mcp</pre>"
            "<p class=n>Claude / Cursor / Windsurf: add as a remote MCP server with that URL. "
            "Local-first instead? <code>pip install litvm-tcg-oracle</code> · "
            "<a href='https://github.com/sailorpepe/litvm-tcg-oracle-mcp'>source</a> · "
            "by <a href='https://the-undesirables.com'>The Undesirables</a></p>"
            "</body></html>")

        async def app(scope, receive, send):
            if scope["type"] == "http" and scope.get("method") == "GET":
                hdrs = {k.decode().lower(): v.decode()
                        for k, v in scope.get("headers", [])}
                if "text/event-stream" not in hdrs.get("accept", ""):
                    body = _LANDING.encode()
                    await send({"type": "http.response.start", "status": 200,
                                "headers": [(b"content-type", b"text/html; charset=utf-8"),
                                            (b"content-length", str(len(body)).encode())]})
                    await send({"type": "http.response.body", "body": body})
                    return
            await inner(scope, receive, send)

        uvicorn.run(app, host=os.getenv("LITVM_MCP_HOST", "127.0.0.1"),
                    port=int(os.getenv("LITVM_MCP_PORT", "8412")))


if __name__ == "__main__":
    main()
