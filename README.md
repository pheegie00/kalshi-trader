# Kalshi Trading Bot

Automated trading bot for Kalshi prediction markets.

## Versions

### v1 (bot.py) - DEPRECATED
Initial aggressive version. Had issues with:
- Overconfident edge calculation
- Too many trades on same market
- Long-term positions locking up capital

### v2 (bot_v2.py) - MODERATE RISK ✅
Redesigned with conservative approach:

| Setting | Value |
|---------|-------|
| Max per trade | 2% or $2 |
| Min edge required | 15% |
| Max trades/day | 2 |
| Max daily loss | $5 |
| Cooldown per market | 24 hours |
| Markets | Short-term only (≤7 days) |

## Setup

1. Install dependencies:
```bash
pip install kalshi-python requests
```

2. Configure credentials in `.env`:
```
KALSHI_API_KEY_ID=your-key-id
```

3. Place your `private_key.pem` in the project directory

4. Run:
```bash
python3 bot_v2.py
```

## Files

- `bot_v2.py` - Main trading bot (moderate risk)
- `bot.py` - Original bot (deprecated)
- `private_key.pem` - Your Kalshi API private key (DO NOT COMMIT)
- `.env` - Environment variables (DO NOT COMMIT)
- `state_v2.json` - Bot state and trade history
- `trades_v2.log` - Trading log

## Risk Management

The bot will automatically stop if:
- Balance drops below $18
- Daily loss exceeds $5
- Daily trades exceed 2

## Strategy

v2 focuses on:
1. **Short-term markets** - Resolution within 7 days
2. **High liquidity** - Min $0.50 bid
3. **Tight spreads** - Max 10% bid-ask spread
4. **High conviction** - Only trades with 15%+ calculated edge
5. **Clear reasoning** - Every trade logged with rationale

---

Built for Phedra by their AI assistant 🤖
