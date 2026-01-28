#!/usr/bin/env python3
"""
Kalshi Trading Bot v2 - Moderate Risk
Focus: Short-term markets, high-conviction trades only
"""

import os
import json
import time
import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
from kalshi_python import Configuration, KalshiClient

# === CONFIGURATION - MODERATE RISK ===
CONFIG = {
    # Risk Management
    "min_balance": 18.00,           # Hard stop
    "max_bet_pct": 0.02,            # Max 2% of bankroll per trade
    "max_bet_usd": 2.00,            # Hard cap $2 per trade
    "max_daily_trades": 2,          # Max 2 trades per day
    "max_daily_loss": 5.00,         # Stop if down $5 in a day
    
    # Trade Selection
    "min_edge": 0.15,               # Only trade if edge > 15%
    "min_liquidity": 50,            # Min bid size in cents
    "max_spread_pct": 0.10,         # Max 10% bid-ask spread
    "trade_cooldown_hours": 24,     # 24hr cooldown per market
    
    # Market Preferences
    "prefer_short_term": True,      # Prioritize markets resolving soon
    "max_days_to_resolution": 7,    # Skip markets >7 days out
    
    # Timing
    "check_interval_sec": 1800,     # Check every 30 minutes
    
    # Series to monitor (short-term focused)
    "btc_series": [
        "KXBTC15M",     # 15-minute (if active)
        "KXBTCMAXD",    # Daily max
    ],
}

# === SETUP ===
BASE_DIR = Path(__file__).parent
LOG_FILE = BASE_DIR / "trades_v2.log"
STATE_FILE = BASE_DIR / "state_v2.json"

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

# === BTC DATA ===
def get_btc_price():
    """Get current BTC price"""
    try:
        r = requests.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={"ids": "bitcoin", "vs_currencies": "usd"},
            timeout=10
        )
        return r.json()["bitcoin"]["usd"]
    except Exception as e:
        log.error(f"BTC price error: {e}")
        return None

def get_btc_24h_change():
    """Get 24h price change percentage"""
    try:
        r = requests.get(
            "https://api.coingecko.com/api/v3/simple/price",
            params={"ids": "bitcoin", "vs_currencies": "usd", "include_24hr_change": "true"},
            timeout=10
        )
        return r.json()["bitcoin"].get("usd_24h_change", 0)
    except:
        return 0

# === MARKET ANALYSIS ===
def find_short_term_markets(client):
    """Find markets resolving within 7 days with good liquidity"""
    tradeable = []
    now = datetime.now(timezone.utc)
    max_resolution = now + timedelta(days=CONFIG["max_days_to_resolution"])
    
    for series in CONFIG["btc_series"]:
        try:
            url = f"https://api.elections.kalshi.com/trade-api/v2/markets?series_ticker={series}&limit=30"
            r = requests.get(url, timeout=10)
            markets = r.json().get("markets", [])
            
            for m in markets:
                status = m.get("status", "")
                yes_bid = m.get("yes_bid", 0) or 0
                yes_ask = m.get("yes_ask", 0) or 0
                close_time_str = m.get("close_time", "")
                
                # Skip inactive markets
                if status != "active" or yes_bid < CONFIG["min_liquidity"]:
                    continue
                
                # Check resolution time
                try:
                    close_time = datetime.fromisoformat(close_time_str.replace("Z", "+00:00"))
                    if close_time > max_resolution:
                        continue  # Too far out
                    days_to_close = (close_time - now).days
                except:
                    continue
                
                # Check spread
                spread = (yes_ask - yes_bid) / 100
                if spread > CONFIG["max_spread_pct"]:
                    continue
                
                tradeable.append({
                    "ticker": m.get("ticker"),
                    "title": m.get("title", m.get("ticker")),
                    "series": series,
                    "yes_bid": yes_bid / 100,
                    "yes_ask": yes_ask / 100,
                    "spread": spread,
                    "close_time": close_time,
                    "days_to_close": days_to_close,
                })
                
        except Exception as e:
            log.warning(f"Error fetching {series}: {e}")
    
    # Sort by closest resolution
    tradeable.sort(key=lambda x: x["close_time"])
    return tradeable

def calculate_edge_conservative(market, btc_price, btc_change):
    """
    Conservative edge calculation.
    Only returns edge if we have HIGH confidence.
    """
    ticker = market["ticker"]
    yes_ask = market["yes_ask"]
    yes_bid = market["yes_bid"]
    days_to_close = market["days_to_close"]
    
    # Parse target price from ticker
    try:
        parts = ticker.split("-")
        target_price = float(parts[-1])
    except:
        return None, 0, ""
    
    # Calculate distance
    if "15M" in ticker:
        # 15-minute market - use momentum
        if btc_change > 1:  # BTC up >1% in 24h - momentum bullish
            my_prob = 0.55
            reasoning = "Short-term bullish momentum"
        elif btc_change < -1:  # BTC down >1%
            my_prob = 0.45
            reasoning = "Short-term bearish momentum"
        else:
            return None, 0, "No clear short-term signal"
            
    elif "MAXD" in ticker:
        # Daily max - will BTC hit this price today?
        distance_pct = (target_price - btc_price) / btc_price
        
        if distance_pct < 0:
            # Already above target
            my_prob = 0.95
            reasoning = f"BTC already above ${target_price:,.0f}"
        elif distance_pct < 0.01:
            # Within 1%
            my_prob = 0.70
            reasoning = f"BTC within 1% of ${target_price:,.0f}"
        elif distance_pct < 0.03 and btc_change > 0.5:
            # Within 3% and trending up
            my_prob = 0.55
            reasoning = f"BTC trending toward ${target_price:,.0f}"
        else:
            return None, 0, "Target too far for daily resolution"
    else:
        return None, 0, "Unknown market type"
    
    # Calculate edge
    yes_edge = my_prob - yes_ask
    no_edge = (1 - my_prob) - (1 - yes_bid)
    
    if yes_edge >= CONFIG["min_edge"]:
        return "yes", yes_edge, reasoning
    elif no_edge >= CONFIG["min_edge"]:
        return "no", no_edge, reasoning
    
    return None, 0, f"Edge too small (YES:{yes_edge:.1%}, NO:{no_edge:.1%})"

# === TRADING ===
def place_order(client, ticker, side, contracts, price_cents):
    """Place order with proper error handling"""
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
        "recent_trades": {},
        "daily_stats": {}
    }

def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2, default=str)

def can_trade_today(state):
    """Check if we've hit daily limits"""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    daily = state.get("daily_stats", {}).get(today, {"trades": 0, "pnl": 0})
    
    if daily["trades"] >= CONFIG["max_daily_trades"]:
        return False, "Daily trade limit reached"
    if daily["pnl"] <= -CONFIG["max_daily_loss"]:
        return False, "Daily loss limit reached"
    return True, "OK"

def can_trade_market(state, ticker):
    """Check cooldown for specific market"""
    recent = state.get("recent_trades", {})
    if ticker not in recent:
        return True
    
    last_trade = datetime.fromisoformat(recent[ticker])
    hours_elapsed = (datetime.now(timezone.utc) - last_trade).total_seconds() / 3600
    return hours_elapsed >= CONFIG["trade_cooldown_hours"]

def record_trade(state, ticker, amount):
    """Record a trade in state"""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    
    if "daily_stats" not in state:
        state["daily_stats"] = {}
    if today not in state["daily_stats"]:
        state["daily_stats"][today] = {"trades": 0, "pnl": 0}
    
    state["daily_stats"][today]["trades"] += 1
    state["recent_trades"][ticker] = datetime.now(timezone.utc).isoformat()
    state["total_trades"] += 1

# === MAIN LOOP ===
def run_bot():
    log.info("=" * 60)
    log.info("🚀 KALSHI BOT v2 - MODERATE RISK")
    log.info(f"Stop if balance < ${CONFIG['min_balance']}")
    log.info(f"Max bet: {CONFIG['max_bet_pct']*100}% or ${CONFIG['max_bet_usd']}")
    log.info(f"Min edge: {CONFIG['min_edge']*100}%")
    log.info(f"Max {CONFIG['max_daily_trades']} trades/day")
    log.info(f"Check every {CONFIG['check_interval_sec']}s")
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
            
            # Check daily limits
            can_trade, reason = can_trade_today(state)
            if not can_trade:
                log.info(f"⏸️ {reason}. Waiting...")
                time.sleep(CONFIG["check_interval_sec"])
                continue
            
            # Get BTC data
            btc_price = get_btc_price()
            btc_change = get_btc_24h_change()
            
            if not btc_price:
                log.warning("Could not get BTC price, waiting...")
                time.sleep(60)
                continue
            
            log.info(f"💰 ${balance:.2f} | BTC ${btc_price:,.0f} ({btc_change:+.1f}% 24h)")
            
            # Find tradeable markets
            markets = find_short_term_markets(client)
            log.info(f"📊 Found {len(markets)} short-term markets")
            
            if not markets:
                log.info("No suitable markets found, waiting...")
                time.sleep(CONFIG["check_interval_sec"])
                continue
            
            # Evaluate markets for edge
            for market in markets[:5]:  # Check top 5 closest to resolution
                ticker = market["ticker"]
                
                # Check cooldown
                if not can_trade_market(state, ticker):
                    log.debug(f"Skipping {ticker} (cooldown)")
                    continue
                
                # Calculate edge
                side, edge, reasoning = calculate_edge_conservative(market, btc_price, btc_change)
                
                if not side:
                    log.debug(f"Skipping {ticker}: {reasoning}")
                    continue
                
                log.info(f"🎯 Found edge on {ticker}")
                log.info(f"   {reasoning}")
                log.info(f"   Edge: {edge:.1%} | Side: {side.upper()}")
                
                # Calculate position size
                price = market["yes_ask"] if side == "yes" else (1 - market["yes_bid"])
                max_bet = min(balance * CONFIG["max_bet_pct"], CONFIG["max_bet_usd"])
                contracts = max(1, int(max_bet / price))
                price_cents = int(price * 100)
                cost = contracts * price
                
                log.info(f"🎲 TRADING: {side.upper()} {contracts}x @ {price_cents}¢ (${cost:.2f})")
                
                order = place_order(client, ticker, side, contracts, price_cents)
                
                if order:
                    log.info(f"✅ Order placed!")
                    state["trades"].append({
                        "time": datetime.now(timezone.utc).isoformat(),
                        "ticker": ticker,
                        "side": side,
                        "contracts": contracts,
                        "price": price_cents,
                        "cost": cost,
                        "edge": edge,
                        "reasoning": reasoning,
                        "btc_price": btc_price
                    })
                    record_trade(state, ticker, cost)
                    save_state(state)
                    break  # One trade per cycle
                else:
                    log.warning("❌ Order failed")
            
            else:
                log.info("😴 No high-conviction trades found")
            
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
    log.info(f"📊 FINAL: ${final_balance:.2f} | P/L: ${pnl:+.2f} | Trades: {state['total_trades']}")
    save_state(state)

if __name__ == "__main__":
    run_bot()
