# Kalshi Trading Strategy

## Overview

Automated trading bot for Kalshi's prediction markets, focusing on short-term BTC/crypto price markets.

**Why Kalshi over Polymarket:**
- ✅ CFTC-regulated (legal in USA)
- ✅ USD deposits (bank/card, no crypto needed)
- ✅ Full API access
- ✅ Similar market mechanics

## What I Need From You

1. **Kalshi Account** — Sign up at kalshi.com
2. **API Credentials:**
   - API Key ID (string)
   - Private Key (`.pem` file contents)
3. **Capital** — Deposit USD into your Kalshi account

## How to Get API Credentials

1. Log in to Kalshi on **web browser** (not mobile app)
2. Go to **Settings** → **API Keys** (or similar)
3. Click **"Create API Key"**
4. Download the private key `.pem` file
5. Copy the API Key ID
6. Send me both (I'll delete immediately)

## Trading Strategy (Same as Polymarket Plan)

### Target Markets
- BTC short-term price predictions
- Crypto volatility markets
- Any high-frequency resolution markets

### Risk Rules
| Rule | Setting |
|------|---------|
| Max bet per trade | 10% of bankroll |
| Max daily loss | 25% of starting capital |
| Stop trading threshold | 40% drawdown |
| Position sizing | Quarter-Kelly criterion |

### Signals
1. **Momentum** — Recent price direction
2. **Order book imbalance** — Bid/ask pressure
3. **External data** — BTC spot price from exchanges
4. **Historical patterns** — Win rates at different probability levels

## API Endpoints

- Base URL: `https://api.elections.kalshi.com/trade-api/v2`
- Auth: RSA key-based (more secure than simple tokens)
- Python SDK: `kalshi-python` (installed ✅)

## Project Status

- [x] Research API
- [x] Install SDK
- [ ] Test read-only access (fetch markets)
- [ ] Get API credentials from you
- [ ] Paper trading phase
- [ ] Live trading (after your approval)

---

*Ready to proceed once you share API credentials.*
