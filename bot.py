#!/usr/bin/env python3
"""
Kalshi BTC Trading Bot
Trades BTC prediction markets with actual liquidity
"""

import os
import json
import time
import logging
from datetime import datetime, timezone
from pathlib import Path

import requests
from kalshi_python import Configuration, KalshiClient

# === CONFIGURATION ===
# MODERATE RISK PROFILE
CONFIG = {
    "min_balance": 18.00,          # Stop trading if balance drops below this
    "max_bet_pct": 0.03,           # Max 3% of bankroll per trade
    "max_bet_usd": 3.00,           # Hard cap $3 per trade
    "min_edge": 0.10,              # Only trade if edge > 10%
    "check_interval_sec": 900,     # Check every 15 minutes
    "trade_cooldown_sec": 14400,   # 4 hour cooldown per market
    "btc_series": [                # Series to monitor (in priority order)
        "KXBTC15M",                # 15-minute markets (if active)
        "KXBTCMAXD",               # Daily BTC max
        "KXBTCMAXY",               # Yearly BTC max
        "KXBTCMINY",               # Yearly BTC min
    ],
}

# === SETUP ===
BASE_DIR = Path(__file__).parent
LOG_FILE = BASE_DIR / "trades.log"
STATE_FILE = BASE_DIR / "state.json"

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

# === KALSHI CLIENT ===
def get_kalshi_client():
    api_key_id = os.getenv("KALSHI_API_KEY_ID") or "09a032c2-20a5-4b95-8da1-b77a76fce84e"
    key_path = BASE_DIR / "private_key.pem"
    
    with open(key_path, "r") as f:
        private_key = f.read()
    
    config = Configuration(host="https://api.elections.kalshi.com/trade-api/v2")
    config.api_key_id = api_key_id
    config.private_key_pem = private_key
    
    return KalshiClient(config)

# === BTC PRICE DATA ===
def get_btc_price():
    """Get current BTC price from CoinGecko"""
    try:
        r = requests.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={"ids": "bitcoin", "vs_currencies": "usd"},
            timeout=10
        )
        return r.json()["bitcoin"]["usd"]
    except Exception as e:
        log.error(f"Failed to get BTC price: {e}")
        return None

def get_btc_history():
    """Get BTC price history for analysis"""
    try:
        r = requests.get(
            "https://api.coingecko.com/api/v3/coins/bitcoin/market_chart",
            params={"vs_currency": "usd", "days": "7"},
            timeout=10
        )
        return r.json()["prices"]
    except Exception as e:
        log.error(f"Failed to get BTC history: {e}")
        return []

def analyze_btc_momentum(history):
    """Analyze BTC price momentum"""
    if len(history) < 10:
        return {"trend": "neutral", "strength": 0}
    
    # Get recent prices
    recent = [p[1] for p in history[-48:]]  # Last ~24 hours
    
    if len(recent) < 2:
        return {"trend": "neutral", "strength": 0}
    
    # Calculate trend
    start = sum(recent[:6]) / 6  # First 3 hours avg
    end = sum(recent[-6:]) / 6    # Last 3 hours avg
    
    pct_change = (end - start) / start
    
    if pct_change > 0.02:
        return {"trend": "bullish", "strength": min(pct_change * 10, 1)}
    elif pct_change < -0.02:
        return {"trend": "bearish", "strength": min(abs(pct_change) * 10, 1)}
    else:
        return {"trend": "neutral", "strength": abs(pct_change) * 10}

# === MARKET ANALYSIS ===
def find_tradeable_markets(client):
    """Find BTC markets with active liquidity using raw API to avoid SDK bugs"""
    tradeable = []
    
    for series in CONFIG["btc_series"]:
        try:
            # Use raw API call to avoid SDK validation errors
            url = f"https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker={series}&limit=20"
            r = requests.get(url, timeout=10)
            data = r.json()
            
            markets = data.get("markets", [])
            log.debug(f"Series {series}: {len(markets)} markets")
            
            for m in markets:
                status = m.get("status", "")
                yes_bid = m.get("yes_bid", 0) or 0
                yes_ask = m.get("yes_ask", 0) or 0
                
                has_bid = yes_bid > 0
                is_active = status == "active"
                
                log.debug(f"  {m.get('ticker')}: status={status}, bid={yes_bid}, active={is_active}")
                
                if is_active and has_bid:
                    tradeable.append({
                        "ticker": m.get("ticker"),
                        "title": m.get("title", m.get("ticker")),
                        "series": series,
                        "yes_bid": yes_bid / 100,
                        "yes_ask": yes_ask / 100,
                        "close_time": m.get("close_time"),
                        "status": status
                    })
        except Exception as e:
            log.warning(f"Error fetching {series}: {e}")
    
    return tradeable

def evaluate_market(market, btc_price, momentum):
    """
    Evaluate if a market has edge worth trading.
    Returns (side, edge, confidence) or (None, 0, 0)
    """
    ticker = market["ticker"]
    yes_bid = market["yes_bid"]
    yes_ask = market["yes_ask"]
    
    # Parse price target from ticker if possible
    # Format: KXBTCMAXY-26DEC31-109999.99
    try:
        parts = ticker.split("-")
        if len(parts) >= 3:
            target_price = float(parts[-1])
        else:
            return None, 0, 0
    except:
        return None, 0, 0
    
    # Calculate probability BTC reaches target
    current_price = btc_price
    
    # Simple model: distance from target + momentum
    if "MAX" in ticker.upper():
        # Market: Will BTC hit this HIGH?
        distance_pct = (target_price - current_price) / current_price
        
        if distance_pct < 0:
            # Already above target - very likely YES
            my_prob = 0.90
        elif distance_pct < 0.05:
            # Within 5% - likely
            my_prob = 0.75 + (momentum["strength"] * 0.1 if momentum["trend"] == "bullish" else -0.05)
        elif distance_pct < 0.15:
            # Within 15% - moderate
            my_prob = 0.50 + (momentum["strength"] * 0.15 if momentum["trend"] == "bullish" else -0.1)
        elif distance_pct < 0.30:
            # 15-30% away
            my_prob = 0.30 + (momentum["strength"] * 0.1 if momentum["trend"] == "bullish" else -0.05)
        else:
            # More than 30% away - unlikely
            my_prob = 0.15
            
    elif "MIN" in ticker.upper():
        # Market: Will BTC hit this LOW?
        distance_pct = (current_price - target_price) / current_price
        
        if distance_pct < 0:
            # Already below target - very likely YES
            my_prob = 0.90
        elif distance_pct < 0.05:
            my_prob = 0.75 + (momentum["strength"] * 0.1 if momentum["trend"] == "bearish" else -0.05)
        elif distance_pct < 0.15:
            my_prob = 0.50 + (momentum["strength"] * 0.15 if momentum["trend"] == "bearish" else -0.1)
        else:
            my_prob = 0.25
    else:
        return None, 0, 0
    
    # Clamp probability
    my_prob = max(0.05, min(0.95, my_prob))
    
    # Calculate edge
    yes_edge = my_prob - yes_ask
    no_edge = (1 - my_prob) - (1 - yes_bid)
    
    if yes_edge > CONFIG["min_edge"]:
        return "yes", yes_edge, my_prob
    elif no_edge > CONFIG["min_edge"]:
        return "no", no_edge, 1 - my_prob
    
    return None, 0, 0

# === TRADING ===
def place_order(client, ticker, side, contracts, price_cents):
    """Place a limit order"""
    try:
        order = client.create_order(
            ticker=ticker,
            action="buy",
            side=side,
            type="limit",
            count=contracts,
            yes_price=price_cents if side == "yes" else None,
            no_price=price_cents if side == "no" else None,
        )
        return order
    except Exception as e:
        log.error(f"Order failed: {e}")
        return None

# === STATE MANAGEMENT ===
def load_state():
    if STATE_FILE.exists():
        with open(STATE_FILE) as f:
            return json.load(f)
    return {
        "trades": [],
        "total_trades": 0,
        "start_balance": None,
        "start_time": datetime.now(timezone.utc).isoformat(),
        "recent_trades": {}  # ticker -> timestamp of last trade
    }

def can_trade_market(state, ticker):
    """Check if we can trade this market (cooldown check)"""
    recent = state.get("recent_trades", {})
    if ticker not in recent:
        return True
    
    last_trade = datetime.fromisoformat(recent[ticker])
    elapsed = (datetime.now(timezone.utc) - last_trade).total_seconds()
    return elapsed >= CONFIG["trade_cooldown_sec"]

def mark_traded(state, ticker):
    """Mark a market as recently traded"""
    if "recent_trades" not in state:
        state["recent_trades"] = {}
    state["recent_trades"][ticker] = datetime.now(timezone.utc).isoformat()

def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2, default=str)

# === MAIN LOOP ===
def run_bot():
    log.info("=" * 60)
    log.info("🚀 KALSHI BTC TRADING BOT STARTING")
    log.info(f"Stop if balance < ${CONFIG['min_balance']}")
    log.info(f"Max bet: {CONFIG['max_bet_pct']*100}% or ${CONFIG['max_bet_usd']}")
    log.info(f"Min edge: {CONFIG['min_edge']*100}%")
    log.info(f"Check interval: {CONFIG['check_interval_sec']}s")
    log.info("=" * 60)
    
    client = get_kalshi_client()
    state = load_state()
    
    # Record starting balance
    balance_resp = client.get_balance()
    start_balance = balance_resp.balance / 100
    if state["start_balance"] is None:
        state["start_balance"] = start_balance
        save_state(state)
    
    log.info(f"💰 Starting balance: ${start_balance:.2f}")
    
    while True:
        try:
            # Check balance
            balance_resp = client.get_balance()
            balance = balance_resp.balance / 100
            
            if balance < CONFIG["min_balance"]:
                log.warning(f"🛑 Balance ${balance:.2f} below ${CONFIG['min_balance']}. STOPPING.")
                break
            
            # Get BTC data
            btc_price = get_btc_price()
            if not btc_price:
                log.warning("Could not get BTC price, waiting...")
                time.sleep(60)
                continue
            
            history = get_btc_history()
            momentum = analyze_btc_momentum(history)
            
            log.info(f"💰 Balance: ${balance:.2f} | BTC: ${btc_price:,.0f} | Trend: {momentum['trend']}")
            
            # Find tradeable markets
            markets = find_tradeable_markets(client)
            log.info(f"📊 Found {len(markets)} markets with liquidity")
            
            if not markets:
                log.info("No tradeable markets found, waiting...")
                time.sleep(CONFIG["check_interval_sec"])
                continue
            
            # Evaluate each market for edge
            best_trade = None
            best_edge = 0
            
            for market in markets[:10]:  # Check top 10
                ticker = market["ticker"]
                
                # Skip if we traded this market recently
                if not can_trade_market(state, ticker):
                    log.debug(f"Skipping {ticker} (cooldown)")
                    continue
                
                side, edge, prob = evaluate_market(market, btc_price, momentum)
                
                if side and edge > best_edge:
                    best_trade = {
                        "market": market,
                        "side": side,
                        "edge": edge,
                        "my_prob": prob
                    }
                    best_edge = edge
            
            if best_trade and best_edge >= CONFIG["min_edge"]:
                market = best_trade["market"]
                side = best_trade["side"]
                edge = best_trade["edge"]
                
                # Calculate position size
                price = market["yes_ask"] if side == "yes" else (1 - market["yes_bid"])
                max_bet = min(balance * CONFIG["max_bet_pct"], CONFIG["max_bet_usd"])
                contracts = max(1, int(max_bet / price))
                price_cents = int(price * 100)
                
                log.info(f"🎲 TRADING: {side.upper()} {contracts}x {market['ticker']} @ {price_cents}¢")
                log.info(f"   Edge: {edge:.1%} | My estimate: {best_trade['my_prob']:.1%}")
                
                order = place_order(client, market["ticker"], side, contracts, price_cents)
                
                if order:
                    log.info(f"✅ Order placed!")
                    state["trades"].append({
                        "time": datetime.now(timezone.utc).isoformat(),
                        "ticker": market["ticker"],
                        "side": side,
                        "contracts": contracts,
                        "price": price_cents,
                        "edge": edge,
                        "btc_price": btc_price,
                        "balance_before": balance
                    })
                    state["total_trades"] += 1
                    mark_traded(state, market["ticker"])  # Add cooldown
                    save_state(state)
                else:
                    log.warning("❌ Order failed")
            else:
                log.info(f"😴 No edge found (best: {best_edge:.1%}), waiting...")
            
            time.sleep(CONFIG["check_interval_sec"])
            
        except KeyboardInterrupt:
            log.info("Bot stopped by user")
            break
        except Exception as e:
            log.error(f"Error: {e}")
            import traceback
            traceback.print_exc()
            time.sleep(60)
    
    # Final summary
    final_balance = client.get_balance().balance / 100
    pnl = final_balance - state["start_balance"]
    log.info(f"📊 FINAL: Balance ${final_balance:.2f} | P/L: ${pnl:+.2f} | Trades: {state['total_trades']}")
    save_state(state)

if __name__ == "__main__":
    run_bot()
