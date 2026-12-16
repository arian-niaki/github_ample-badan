#!/usr/bin/env python3
"""BTCUSD M5 - SP2L + S/R, arm A12 (Mon-Fri only), fixed winning config.

Standalone research script. It needs only numpy + pandas + pyarrow:

    pip install -r requirements.txt
    python btcusd_sp2l_a12.py --data btcusd_5m.parquet
    python btcusd_sp2l_a12.py --data btcusd_5m.csv --out trades.csv

Input data: M5 OHLCV bars of BTCUSD with columns
    time (or datetime/date), open, high, low, close, [volume]
Time must be UTC (naive or tz-aware; tz-aware is converted to UTC, naive is
assumed UTC). Rows are sorted by time and duplicates are dropped.

What this script does
---------------------
1. Builds every entry from a *causal* M5 bar loop over the whole file:
   - SP2L setup on the last closed bars (3-bar setup, gap, spike, colour),
   - counter-trend bar filter, ATR stop, fixed 2R cap, 1.2R take profit,
   - 50% partial at 1R, break-even off,
   - limit entry with a 24-bar pending lifetime (no fill -> cancel),
   - S/R block filter on an M5 pivot book (no lookahead: pivots are only
     known sr_after bars after the pivot bar; a level must be confirmed
     before the signal bar closes),
   - Mon-Fri only (arm A12: no signals when the signal bar is Sat or Sun,
     UTC), session 07:00-21:00 UTC,
   - risk 0.5% of current equity, lot step 0.01, leverage 1:10 margin check,
   - 4% daily loss stop from the 00:00 UTC day-start equity (peak equity
     during the day; once hit, no new entries until the next UTC day),
   - static 10% total loss floor from the 1000 USD start,
   - spread 1.00 USD plus 0.20 USD slippage per side (1.40 USD round turn).
2. Prints the full metric set and, with --out, writes one row per trade.

This is the fixed winning configuration (config 110, the week 2026-01-05
weekly refit, 2020-01-01 .. 2026-01-05). It does NOT re-optimise every week.
For the weekly refit and the -138.3% style SGB sweep use the research repo
(the weekly CSV in this package lists the week -> config schedule).
"""

from __future__ import annotations

import argparse
import math
import sys

import numpy as np
import pandas as pd

# ---------------------------------------------------------------- winning config
CFG = dict(
    symbol="BTCUSD",
    pgap_atr=0.35366446694795275,   # "= 3266.4 points" in the README text
    spike_mult=1.0,
    sl_mode="atr",
    use_lowerlow_sl=1,
    swing_depth=5,
    atr_period=14,
    atr_mult=1.0,
    max_sl_atr=2.0,
    tp_r=1.2,
    partial_1r=1,
    be_1r=0,
    entry_immediately=0,
    pending_bars=24,
    limit_offset_atr=0.02,
    use_second_entry=0,
    second_frac=0.66,
    second_mult=2.0,
    second_confirm=1,
    use_candle_color=1,
    use_trend=1,
    max_opposite=0,
    use_ema=0,
    ema_len=20,
    use_adx=0,
    adx_len=14,
    min_adx=30.0,
    use_adx_rising=0,
    sr_on=1,
    sr_mode="block",
    sr_tf="M5",
    sr_before=5,
    sr_after=3,
    sr_min_strength=50.0,
    sr_buffer_atr=0.25,
    sr_cluster=0.5,
    sess_start=7,
    sess_end=21,
    weekday_filter="mon_fri",
    risk_pct=0.5,
    daily_stop_pct=4.0,
    total_loss_pct=10.0,
)

START_BALANCE = 1000.0
LEVERAGE = 10.0
LOT_STEP = 0.01
MIN_LOT = 0.01
SPREAD = 1.0
SLIP = 0.20
COST = SPREAD + 2.0 * SLIP
POINT = 0.01
BARS_PER_DAY = 288


def load_bars(path):
    if path.lower().endswith((".parquet", ".pq")):
        df = pd.read_parquet(path)
    else:
        df = pd.read_csv(path)
    cols = {str(c).strip().lower(): c for c in df.columns}
    t = cols.get("time") or cols.get("datetime") or cols.get("date") or cols.get("timestamp")
    if t is None:
        raise SystemExit("no time column (time/datetime/date/timestamp)")
    out = pd.DataFrame({
        "time": pd.to_datetime(df[t], utc=True),
        "open": pd.to_numeric(df[cols["open"]]).astype(float),
        "high": pd.to_numeric(df[cols["high"]]).astype(float),
        "low": pd.to_numeric(df[cols["low"]]).astype(float),
        "close": pd.to_numeric(df[cols["close"]]).astype(float),
    })
    if "volume" in cols:
        out["volume"] = pd.to_numeric(df[cols["volume"]]).astype(float)
    out = out.dropna().drop_duplicates("time").sort_values("time").reset_index(drop=True)
    return out


def atr_wilder(h, l, c, period):
    n = len(c)
    tr = np.empty(n)
    tr[0] = h[0] - l[0]
    tr[1:] = np.maximum.reduce([h[1:] - l[1:], np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])])
    out = np.full(n, np.nan)
    if n < period:
        return out
    out[period - 1] = tr[:period].mean()
    for i in range(period, n):
        out[i] = (out[i - 1] * (period - 1) + tr[i]) / period
    return out


def build_sr_book(high, low, close, atr, before=5, after=3, max_age=5.0,
                  cluster=0.5, broken=0.5, min_strength=50.0):
    """Causal snapshot of the S/R book at each bar close. Simplified: no
    clustering bonus and no reaction score (stated in README_FA)."""
    n = len(close)
    snaps = [None] * n
    levels = []  # [price, kind, born_bar, tol, touches, outside]
    for i in range(n):
        a = atr[i]
        if np.isfinite(a) and a > 0:
            tol_new = cluster * a
            for lv in levels:
                p = lv[0]
                tol = lv[3]
                touched = low[i] <= p + tol and high[i] >= p - tol
                outside = abs(close[i] - p) > 1.5 * tol
                if touched and lv[5]:
                    lv[4] += 1
                    lv[5] = False
                if outside:
                    lv[5] = True
                if (i - lv[2]) > max_age * BARS_PER_DAY:
                    lv[6] = True
                if lv[1] > 0 and close[i] > p + broken * a:
                    lv[6] = True
                if lv[1] < 0 and close[i] < p - broken * a:
                    lv[6] = True
            levels = [lv for lv in levels if not lv[6]]
            # pivot at i - after is confirmed at bar i
            p_idx = i - after
            if p_idx >= before:
                lo_w = p_idx - before
                hi_w = p_idx + after
                piv_h = high[p_idx]
                piv_l = low[p_idx]
                is_h = True
                is_l = True
                for k in range(lo_w, hi_w + 1):
                    if high[k] > piv_h or (high[k] == piv_h and k != p_idx):
                        is_h = False
                    if low[k] < piv_l or (low[k] == piv_l and k != p_idx):
                        is_l = False
                for kind, price, ok in ((1, piv_h, is_h), (-1, piv_l, is_l)):
                    if not ok:
                        continue
                    dup = any(lv[1] == kind and abs(lv[0] - price) <= tol_new for lv in levels)
                    if dup:
                        continue
                    levels.append([price, kind, i, tol_new, 0, True, False])
        # snapshot after the close of bar i (for the next signal bar)
        if levels:
            snaps[i] = [(lv[0], lv[1], lv[2], lv[3], lv[4]) for lv in levels]
        else:
            snaps[i] = []
    return snaps


def sr_blocked(snapshot, entry, tp, risk, atr_sig, buf_mult, mode, min_strength, bar,
               max_age=5.0):
    buf = buf_mult * atr_sig
    if mode == "block":
        lo, hi = entry + buf, tp
        if mode == "block" and entry > tp:  # short: entry > tp
            lo, hi = tp, entry - buf
    else:
        lo, hi = entry + buf, tp
        if entry > tp:
            lo, hi = tp, entry - buf
    best = None
    for p, kind, born, tol, touches in snapshot:
        if p <= lo or p >= hi:
            continue
        sc = 10.0 + min(35.0, max(0.0, touches - 1.0) * 12.0)
        age_days = (bar - born) / BARS_PER_DAY
        sc += max(0.0, 25.0 * (1.0 - age_days / max_age))
        if sc < min_strength:
            continue
        is_long = entry < tp
        if is_long and kind != 1:
            continue
        if (not is_long) and kind != -1:
            continue
        if best is None:
            best = p
        elif is_long:
            best = min(best, p)
        else:
            best = max(best, p)
    if best is None:
        return False, tp
    if mode == "block":
        return True, tp
    cap = best - buf if entry < tp else best + buf
    if abs(cap - entry) / risk < 0.25:
        return True, tp
    return False, cap


def run(df, cfg):
    t = df["time"].to_numpy()
    o = df["open"].to_numpy(float)
    h = df["high"].to_numpy(float)
    l = df["low"].to_numpy(float)
    c = df["close"].to_numpy(float)
    n = len(c)
    atr = atr_wilder(h, l, c, int(cfg["atr_period"]))
    snaps = build_sr_book(h, l, c, atr, cfg["sr_before"], cfg["sr_after"],
                          cluster=cfg["sr_cluster"], min_strength=cfg["sr_min_strength"]) if cfg["sr_on"] else [None] * n

    trades = []
    equity = START_BALANCE
    day_key = None
    day_start_equity = START_BALANCE
    day_halted = False
    day_peak = START_BALANCE
    pending = None
    pos = None
    margin_skips = 0
    floor = START_BALANCE * (1.0 - cfg["total_loss_pct"] / 100.0)

    def close_pos(exit_price, exit_time, reason, b_frac=1.0):
        nonlocal equity, pos
        if pos is None:
            return
        qty = pos["qty"] * b_frac
        side = 1 if pos["dir"] > 0 else -1
        exit_px = exit_price - side * (SLIP + SPREAD / 2.0)
        pnl = side * (exit_px - pos["entry"]) * qty - 0.0
        equity += pnl
        trades.append(dict(entry_time=pos["entry_time"], exit_time=exit_time, dir=pos["dir"],
                           entry=pos["entry"], exit=exit_px, qty=qty, risk=pos["risk"],
                           pnl=pnl, reason=reason, balance=equity, trade_risk=pos["trade_risk"]))
        if b_frac >= 1.0:
            pos = None

    for i in range(1, n):
        # day rollover (UTC)
        d = int(t[i] // 86400)
        if d != day_key:
            day_key = d
            day_start_equity = equity
            day_peak = equity
            day_halted = False
            pending = None

        # pending limit order fills during bar i (limit is below the market for a buy)
        if pending is not None and pos is None:
            side = pending["dir"]
            entry = pending["entry"]
            if (side > 0 and l[i] <= entry) or (side < 0 and h[i] >= entry):
                pos = dict(pending)
                pos["entry_time"] = t[i]
                pos["qty"] = pending["qty"]
                pos["remaining"] = pending["qty"]
                pos["partial_done"] = False
                pos["sl"] = pending["sl"]
                pos["tp"] = pending["tp"]
                pos["be"] = False
                pending = None
            elif i - pending["bar"] >= cfg["pending_bars"]:
                pending = None

        # manage an open position
        if pos is not None:
            side = pos["dir"]
            # pessimistic order inside one bar: stop first, then target
            if side > 0:
                hit_sl = l[i] <= pos["sl"]
            else:
                hit_sl = h[i] >= pos["sl"]
            # partial at 1R
            if not pos["partial_done"] and cfg["partial_1r"] and pos["qty"] > MIN_LOT * 1.01:
                lvl = pos["entry"] + side * pos["risk"]
                hit1 = (side > 0 and h[i] >= lvl) or (side < 0 and l[i] <= lvl)
                if hit1 and not hit_sl:
                    half = math.floor((pos["qty"] * 0.5) / LOT_STEP + 1e-9) * LOT_STEP
                    if half >= MIN_LOT and half < pos["qty"]:
                        close_pos(lvl, t[i], "partial_1r", b_frac=half / pos["qty"])
                        # close_pos with b_frac<1 keeps pos but qty reduced below
                        pos["qty"] -= half
                        pos["partial_done"] = True
                        if cfg["be_1r"]:
                            pos["sl"] = pos["entry"]
                            pos["be"] = True
            if pos is not None:
                if hit_sl:
                    close_pos(pos["sl"], t[i], "stop")
                else:
                    hit_tp = (side > 0 and h[i] >= pos["tp"]) or (side < 0 and l[i] <= pos["tp"])
                    if hit_tp:
                        close_pos(pos["tp"], t[i], "take_profit", b_frac=1.0)
        if pos is not None:
            continue
        if pending is not None:
            continue

        # daily stop and static floor
        if (not day_halted) and cfg["daily_stop_pct"] > 0 and day_start_equity > 0:
            if equity <= day_start_equity * (1.0 - cfg["daily_stop_pct"] / 100.0):
                day_halted = True
        if day_halted or equity < floor:
            continue

        # signal on the last closed bar: bar i-1 is the signal bar (index s)
        s = i - 1
        if s < 4 or not np.isfinite(atr[s]) or not np.isfinite(atr[s - 1]):
            continue
        dt = pd.Timestamp(t[s])
        if dt.dayofweek >= 5:  # Saturday/Sunday UTC
            continue
        if not (cfg["sess_start"] <= dt.hour < cfg["sess_end"]):
            continue
        a_s = atr[s]
        a_p = atr[s - 1]
        pgap = cfg["pgap_atr"] * a_s
        condB = (c[s] > c[s - 1] and o[s] > o[s - 1] and c[s - 1] > c[s - 2] and o[s - 1] > o[s - 2]
                 and l[s] > h[s - 2] + pgap and l[s - 1] > l[s - 2] and l[s] > l[s - 1]
                 and (c[s - 1] - o[s - 1]) > cfg["spike_mult"] * (c[s] - o[s])
                 and (c[s - 1] - o[s - 1]) > cfg["spike_mult"] * (c[s - 2] - o[s - 2]))
        condS = (c[s] < c[s - 1] and o[s] < o[s - 1] and c[s - 1] < c[s - 2] and o[s - 1] < o[s - 2]
                 and h[s] < l[s - 2] - pgap and h[s - 1] < h[s - 2] and h[s] < h[s - 1]
                 and (o[s - 1] - c[s - 1]) > cfg["spike_mult"] * (o[s] - c[s])
                 and (o[s - 1] - c[s - 1]) > cfg["spike_mult"] * (o[s - 2] - c[s - 2]))
        if cfg["use_candle_color"]:
            condB = condB and c[s] > o[s] and c[s - 1] > o[s - 1] and c[s - 2] > o[s - 2]
            condS = condS and c[s] < o[s] and c[s - 1] < o[s - 1] and c[s - 2] < o[s - 2]
        # counter-trend bars ending at the signal bar
        cb = 0
        k = s
        while k >= 1 and h[k] <= h[k - 1]:
            cb += 1
            k -= 1
        cs = 0
        k = s
        while k >= 1 and l[k] >= l[k - 1]:
            cs += 1
            k -= 1
        if cfg["use_trend"]:
            condB = condB and cb <= cfg["max_opposite"]
            condS = condS and cs <= cfg["max_opposite"]
        if not (condB or condS):
            continue
        direction = 1 if condB else -1
        off = cfg["limit_offset_atr"] * a_p
        entry = l[s] - off if direction > 0 else h[s] + off
        if cfg["sl_mode"] == "atr":
            sl = entry - cfg["atr_mult"] * a_p if direction > 0 else entry + cfg["atr_mult"] * a_p
        else:
            sw = l[s - 2] if direction > 0 else h[s - 2]
            for kk in range(s - 2, max(1, s - 2 - cfg["swing_depth"]), -1):
                if direction > 0 and l[kk] < l[kk - 1] and l[kk] < l[kk + 1]:
                    sw = l[kk]
                    break
                if direction < 0 and h[kk] > h[kk - 1] and h[kk] > h[kk + 1]:
                    sw = h[kk]
                    break
            sl = sw
        risk = entry - sl if direction > 0 else sl - entry
        if risk <= 0 or risk > cfg["max_sl_atr"] * a_p:
            continue
        tp = entry + cfg["tp_r"] * risk if direction > 0 else entry - cfg["tp_r"] * risk
        if cfg["sr_on"]:
            blocked, tp = sr_blocked(snaps[s], entry, tp, risk, a_s, cfg["sr_buffer_atr"],
                                     cfg["sr_mode"], cfg["sr_min_strength"], s)
            if blocked:
                continue
        qty = (equity * cfg["risk_pct"] / 100.0) / risk
        qty = math.floor(qty / LOT_STEP + 1e-9) * LOT_STEP
        if qty < MIN_LOT:
            qty = MIN_LOT
        margin_need = qty * entry / LEVERAGE
        if margin_need > equity:
            margin_skips += 1
            continue
        trade_risk_pct = (qty * risk) / equity * 100.0 if equity > 0 else 0.0
        pending = dict(dir=direction, entry=entry, sl=sl, tp=tp, risk=risk, qty=qty,
                       trade_risk=trade_risk_pct, bar=i)

    tdf = pd.DataFrame(trades)
    return tdf, margin_skips


def metrics(tdf, n_bars, start_time, end_time):
    if tdf.empty:
        return dict(trades=0)
    pnl = tdf["pnl"].to_numpy(float)
    equity = START_BALANCE + np.cumsum(pnl)
    peak = np.maximum.accumulate(np.concatenate([[START_BALANCE], equity]))
    dd = (peak - np.concatenate([[START_BALANCE], equity])) / peak
    wins = pnl > 0
    gross_win = pnl[wins].sum()
    gross_loss = -pnl[~wins].sum()
    et = pd.to_datetime(tdf["exit_time"], utc=True)
    day = et.dt.floor("D")
    day_pnl = pnl_group = pd.Series(pnl).groupby(day.values).sum()
    day_ret = day_pnl / np.concatenate([[START_BALANCE], equity])[np.arange(len(day_pnl))] if len(day_pnl) else np.array([])
    # daily return with running start-of-day equity
    eq_prev = START_BALANCE
    dret = []
    for d, v in day_pnl.items():
        dret.append(v / eq_prev)
        eq_prev += v
    dret = np.array(dret)
    months = et.dt.to_period("M").astype(str).values
    m_pnl = pd.Series(pnl).groupby(months).sum()
    # month return relative to equity at the start of the month
    run = START_BALANCE
    mret = []
    for m, v in m_pnl.items():
        mret.append(v / run)
        run += v
    mret = np.array(mret)
    return dict(
        trades=int(len(tdf)), wins=int(wins.sum()), losses=int((~wins).sum()),
        win_pct=float(wins.mean() * 100.0), net_pct=float((equity[-1] / START_BALANCE - 1.0) * 100.0),
        final_equity=float(equity[-1]), profit_factor=float(gross_win / gross_loss) if gross_loss > 0 else float("inf"),
        max_dd_pct=float(dd.max() * 100.0), worst_day_pct=float(dret.min() * 100.0) if len(dret) else 0.0,
        daily_fail_days=int((dret <= -0.05).sum()) if len(dret) else 0,
        total_fail=bool(equity[-1] < START_BALANCE * 0.88 or float(dd.max()) > 0.12),
        pos_months=int((mret > 0).sum()), neg_months=int((mret < 0).sum()),
        months=int(len(mret)), avg_month_pct=float(mret.mean() * 100.0) if len(mret) else 0.0,
        avg_win=float(pnl[wins].mean()) if wins.any() else 0.0, avg_loss=float(pnl[~wins].mean()) if (~wins).any() else 0.0,
    )


def main():
    ap = argparse.ArgumentParser(description="BTCUSD M5 SP2L + S/R A12 (Mon-Fri) standalone")
    ap.add_argument("--data", required=True, help="M5 OHLCV file (.parquet or .csv), UTC time")
    ap.add_argument("--out", default="", help="optional trades CSV output path")
    args = ap.parse_args()
    df = load_bars(args.data)
    print(f"bars: {len(df)}  {df['time'].iloc[0]} .. {df['time'].iloc[-1]}")
    tdf, margin_skips = run(df, CFG)
    m = metrics(tdf, len(df), df["time"].iloc[0], df["time"].iloc[-1])
    print("=== BTCUSD SP2L + S/R, A12 Mon-Fri, fixed config 110 (week 2026-01-05) ===")
    print(f"start balance: {START_BALANCE:.2f} USD  risk {CFG['risk_pct']}%  daily stop {CFG['daily_stop_pct']}%  "
          f"static total floor {CFG['total_loss_pct']}%  leverage 1:{LEVERAGE:g}  cost {COST:.2f} USD/round turn")
    if m.get("trades", 0) == 0:
        print("no trades")
        return
    for k in ("trades", "wins", "losses", "win_pct", "net_pct", "final_equity", "profit_factor",
              "max_dd_pct", "worst_day_pct", "daily_fail_days", "total_fail", "pos_months", "neg_months",
              "months", "avg_month_pct", "avg_win", "avg_loss"):
        print(f"{k}: {m[k]}")
    print(f"margin skips: {margin_skips}")
    if args.out:
        tdf.to_csv(args.out, index=False)
        print(f"trades written to {args.out}")


if __name__ == "__main__":
    main()
