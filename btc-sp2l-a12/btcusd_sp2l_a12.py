#!/usr/bin/env python3
"""BTCUSD M5 SP2L + S/R -- WEEKLY WALK-FORWARD OPTIMIZER (A12 Mon-Fri).

The script re-optimizes the full strategy input space every week with only
closed past weeks, picks the best config for the next week and trades it.
It can also refit on the newest data and write fresh config files for the MT5
EA / Pine defaults.

Two profiles
------------
--profile original  : the ORIGINAL +138.3% weekly-refit version (old prop
                      ledger label; same logic on the real no-payout ledger
                      = +158.65% at 1000 USD).  Fixed 0.5% risk, no 12% fix,
                      hysteresis margin 0.15, no idle fallback, no month lock.
                      Default output folder: ./a12_original
--profile sgb_fix   : recommended SGB defaults (default profile): 12% fix
                      (risk 0.3% above initial / 0.2% below, 1% soft floor
                      guard at 0.1%, 4-week idle fallback), refit hysteresis
                      margin 0.05, 3% monthly profit lock, 5% daily stop.
                      Default output folder: this script's folder.

Two modes
---------
Batch backtest (default):
    python btcusd_sp2l_a12.py --data btcusd_5m.parquet --mode batch
  Builds the 280-config candidate pool once (cached and resumable), runs the
  weekly refit and prints the metrics under the SGB accounting views.

Update mode (refit on latest data for next week):
    python btcusd_sp2l_a12.py --data btcusd_5m.parquet --mode update
  Writes the config .txt and weekly .csv. The MT5 EA reads these files.

Candidate pool: 200 random configurations from the full input space, scored on
the warm-up weeks only, plus 80 mutations around the best 8. Candidate configs
are pure functions of the seed, not of the future. The saved cache is
`cache/pool.npz` + `cache/pool.json`; delete the cache or pass --rebuild to
start again. Each chunk of 10 simulated configs is checkpointed, so an
interrupted build resumes where it stopped.

Input data: M5 OHLCV for BTCUSD, UTC, columns time (or datetime/date/timestamp),
open, high, low, close, optional volume. .parquet or .csv.
Requires only numpy, pandas, pyarrow.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import zlib
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# GitHub-friendly fallback: if the sp2l_engine folder is missing next to this
# file (for example after copying only the script and sp2l_engine.b64 from the
# repository), unpack the compressed engine once from sp2l_engine.b64.
if not (HERE / "sp2l_engine" / "strategy.py").exists():
    _blob = ""
    if (HERE / "sp2l_engine.b64").exists():
        _blob = (HERE / "sp2l_engine.b64").read_text()
    else:
        _parts = sorted(HERE.glob("sp2l_engine.b64.*"))
        if _parts:
            _blob = "".join(p.read_text() for p in _parts)
    if _blob:
        import base64 as _b64
        import json as _json
        import lzma as _lzma
        _raw = _lzma.decompress(_b64.b64decode(_blob))
        _files = _json.loads(_raw.decode())
        (HERE / "sp2l_engine").mkdir(exist_ok=True)
        for _name, _text in _files.items():
            (HERE / "sp2l_engine" / _name).write_text(_text)

from sp2l_engine import data as D            # noqa: E402
from sp2l_engine import space as S           # noqa: E402
from sp2l_engine import strategy as ST       # noqa: E402
from sp2l_engine import walkforward as WF    # noqa: E402
from sp2l_engine import sgb as SGB           # noqa: E402

SYM = "BTCUSD"
SEED = 20261213
N_COARSE = 200
N_REFINE = 80
SIZES = [1000.0, 5000.0, 10000.0, 25000.0]
ACTIVITY_WEEKS = 4

PROFILES = {
    "original": dict(
        risk_pct=0.5, risk_low_pct=0.5, floor_buffer_pct=0.0, floor_guard_risk_pct=0.5,
        margin=0.15, idle_weeks=0, month_lock_pct=0.0,
        suffix="_original", out_sub="a12_original",
        label="ORIGINAL +138.3% weekly-refit version (old prop ledger label; "
              "real no-payout ledger = +158.65%; SGB fixed 0.5% = +87.67%)",
    ),
    "sgb_fix": dict(
        risk_pct=0.3, risk_low_pct=0.2, floor_buffer_pct=1.0, floor_guard_risk_pct=0.1,
        margin=0.05, idle_weeks=4, month_lock_pct=3.0,
        suffix="", out_sub="",
        label="RECOMMENDED SGB defaults (12% fix to 0.3%/0.2% + guard, refit "
              "margin 0.05, 3% monthly profit lock, 4-week idle fallback)",
    ),
}
PROFILE = PROFILES["sgb_fix"]
PROFILE_NAME = "sgb_fix"


# ------------------------------------------------------------------ data
def load_bars(path: str) -> pd.DataFrame:
    p = Path(path)
    if p.suffix.lower() in (".parquet", ".pq"):
        df = pd.read_parquet(p)
    else:
        df = pd.read_csv(p)
    cols = {str(c).strip().lower(): c for c in df.columns}
    if not isinstance(df.index, pd.DatetimeIndex):
        t = cols.get("time") or cols.get("datetime") or cols.get("date") or cols.get("timestamp")
        if t is None:
            raise SystemExit("no time column (time/datetime/date/timestamp)")
        out = pd.DataFrame({"time": pd.to_datetime(df[t], utc=True)})
        for c in ("open", "high", "low", "close"):
            if c not in cols:
                raise SystemExit(f"no {c} column")
            out[c] = pd.to_numeric(df[cols[c]], errors="coerce")
        if "volume" in cols:
            out["volume"] = pd.to_numeric(df[cols["volume"]], errors="coerce").fillna(0.0)
        df = out.set_index("time")
    else:
        df = df.copy()
        if "volume" not in df.columns:
            df["volume"] = 0.0
    df.index = pd.to_datetime(df.index, utc=True).as_unit("ns")
    for c in ("open", "high", "low", "close"):
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    df = df[["open", "high", "low", "close", "volume"]].dropna(
        subset=["open", "high", "low", "close"])
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df


def fingerprint(df: pd.DataFrame) -> dict:
    return dict(bars=int(len(df)), first=str(df.index.min()), last=str(df.index.max()),
                last_ns=int(df.index.max().value))


# ---------------------------------------------------------- candidate pool
def make_coarse(rng, n=N_COARSE):
    return [S.sample(rng, 1) for _ in range(n)]


def add_refine(cfgs, rows, rng):
    """Add 80 mutations around the best 8 warm-up configs (deterministic)."""
    warm = np.zeros(len(cfgs))
    wc = np.zeros(len(cfgs))
    for r in rows:
        a, w = int(r[0]), int(r[1])
        if a < len(cfgs) and w < WF.FIRST_TRADE_IDX:
            warm[a] += r[3] * r[7]
            wc[a] += 1
    rank = np.argsort(-(warm / np.maximum(wc, 1)))
    for k in range(min(8, len(rank))):
        base = cfgs[int(rank[k])]
        for _ in range(max(1, N_REFINE // 8)):
            cfgs.append(S.mutate(base, rng, n=int(rng.integers(1, 3))))
    return cfgs


def simulate_rows(cfgs, start_idx, existing_rows, cache_dir: Path, chunk: int = 10):
    """Simulate configs from start_idx with checkpointing (resumable)."""
    rows = list(existing_rows)
    ctx = ST.context(SYM)
    end = WF.LAST_WEEK + pd.Timedelta(weeks=1)
    partial = cache_dir / "partial.npz"
    t0 = time.time()
    for a in range(start_idx, len(cfgs)):
        res = ST.simulate(ctx, cfgs[a], WF.FIRST_WEEK, end, collect=True,
                          balance=WF.POOL_BALANCE, min_lot_mode="frac", swap_on=False)
        for t in res["trade_list"] or []:
            rows.append((a, WF._week_of(t.exit_ns), t.risk_price, t.r_mult,
                         t.entry_ns, t.exit_ns, t.entry, t.entered_q, t.side, t.signal_bar))
        if (a + 1) % chunk == 0 or a + 1 == len(cfgs):
            arr = np.array(rows, float) if rows else np.zeros((0, 10))
            np.savez_compressed(partial, cfg=arr[:, 0].astype(np.int16),
                                wk=arr[:, 1].astype(np.int16), r0=arr[:, 2],
                                r=arr[:, 3], t_in=arr[:, 4].astype(np.int64),
                                t_out=arr[:, 5].astype(np.int64), px=arr[:, 6],
                                mult=arr[:, 7], side=arr[:, 8].astype(np.int64),
                                sbar=arr[:, 9].astype(np.int32))
            print(f"  simulated {a + 1}/{len(cfgs)} configs, {len(rows)} trades "
                  f"({time.time() - t0:.0f}s this run)", flush=True)
    return rows


def load_or_build_pool(cache_dir: Path, rebuild: bool = False):
    cache_dir.mkdir(parents=True, exist_ok=True)
    final_npz = cache_dir / "pool.npz"
    final_meta = cache_dir / "pool.json"
    fp = fingerprint(D.load_m5(SYM))
    if final_npz.exists() and final_meta.exists() and not rebuild:
        meta = json.loads(final_meta.read_text())
        if meta.get("fingerprint") == fp and len(meta.get("configs", [])) == N_COARSE + N_REFINE:
            z = np.load(final_npz)
            arrs = {k: z[k] for k in z.files}
            cfgs = [S.from_json(d) for d in meta["configs"]]
            print(f"pool loaded from cache: {len(cfgs)} configs, {len(arrs['cfg'])} trades", flush=True)
            return WF.Pool(cfgs, arrs["cfg"], arrs["wk"], arrs["r0"], arrs["r"], arrs["t_in"],
                           arrs["t_out"], arrs["px"], arrs["mult"], arrs["side"], arrs["sbar"]), fp

    partial = cache_dir / "partial.npz"
    pmeta = cache_dir / "partial.json"
    rng = np.random.default_rng(SEED + zlib.crc32(SYM.encode()) % 100_000)
    cfgs = make_coarse(rng)
    rows: list[tuple] = []
    done = 0
    if partial.exists() and pmeta.exists() and not rebuild:
        pm = json.loads(pmeta.read_text())
        if pm.get("fingerprint") == fp and pm.get("done", 0) <= N_COARSE:
            z = np.load(partial)
            rows = [tuple(x) for x in zip(z["cfg"], z["wk"], z["r0"], z["r"], z["t_in"],
                                          z["t_out"], z["px"], z["mult"], z["side"], z["sbar"])]
            done = int(pm["done"])
            print(f"resuming pool build at {done}/{N_COARSE}", flush=True)
    if done < N_COARSE:
        rows = simulate_rows(cfgs, done, rows, cache_dir)
        done = N_COARSE
        pmeta.write_text(json.dumps(dict(fingerprint=fp, done=done)))
    cfgs = add_refine(cfgs, rows, rng)
    done_all = N_COARSE
    if partial.exists() and not rebuild:
        z = np.load(partial)
        if len(z["cfg"]) and int(np.max(z["cfg"])) >= N_COARSE:
            keep = z["cfg"] >= N_COARSE
            if keep.any():
                done_all = max(done_all, int(np.max(z["cfg"][keep])) + 1)
                rows = [r for r in rows if r[0] < N_COARSE]
                rows += [tuple(x) for x in zip(z["cfg"][keep], z["wk"][keep], z["r0"][keep],
                                               z["r"][keep], z["t_in"][keep], z["t_out"][keep],
                                               z["px"][keep], z["mult"][keep], z["side"][keep],
                                               z["sbar"][keep])]
                print(f"resuming refine at {done_all}/{N_COARSE + N_REFINE}", flush=True)
    if done_all < len(cfgs):
        rows = simulate_rows(cfgs, done_all, rows, cache_dir)
    arr = np.array(rows, float) if rows else np.zeros((0, 10))
    arrs = dict(cfg=arr[:, 0].astype(np.int16), wk=arr[:, 1].astype(np.int16),
                r0=arr[:, 2], r=arr[:, 3], t_in=arr[:, 4].astype(np.int64),
                t_out=arr[:, 5].astype(np.int64), px=arr[:, 6], mult=arr[:, 7],
                side=arr[:, 8].astype(np.int64), sbar=arr[:, 9].astype(np.int32))
    np.savez_compressed(final_npz, **arrs)
    final_meta.write_text(json.dumps(dict(fingerprint=fp, configs=[S.to_json(c) for c in cfgs])))
    if partial.exists():
        partial.unlink()
    if pmeta.exists():
        pmeta.unlink()
    print(f"pool complete: {len(cfgs)} configs, {len(arrs['cfg'])} trades", flush=True)
    return WF.Pool(cfgs, arrs["cfg"], arrs["wk"], arrs["r0"], arrs["r"], arrs["t_in"],
                   arrs["t_out"], arrs["px"], arrs["mult"], arrs["side"], arrs["sbar"]), fp


# ------------------------------------------------------------ weekly refit
def a12_mask(pool) -> np.ndarray:
    ctx = ST.context(SYM)
    dow = ctx.dow[np.clip(pool.sbar.astype(np.int64), 0, len(ctx.dow) - 1)]
    return (dow >= 0) & (dow <= 4)


def view_mask(pool, mask: np.ndarray):
    return WF.Pool(pool.cfgs, pool.cfg[mask], pool.wk[mask], pool.r0[mask], pool.r[mask],
                   pool.t_in[mask], pool.t_out[mask], pool.px[mask], pool.mult[mask],
                   pool.side[mask], pool.sbar[mask])


def assign_weekly(pv, idle_weeks: int = 0, activity_weeks: int = 4,
                  margin: float | None = None):
    assign: list[int] = []
    reasons: list[str] = []
    inc = None
    last_trade_w = -999
    for w in range(len(WF.WEEKS)):
        if w < WF.FIRST_TRADE_IDX:
            k, sc, why = WF.choose(pv, w, None, margin=margin)
            assign.append(k)
            reasons.append("warm-up")
            inc = k
            continue
        if idle_weeks and w - last_trade_w >= idle_weeks:
            ok = WF.gate(pv, w)
            Cw = pv.C[:, max(0, w - activity_weeks):w].sum(axis=1)
            Rw = pv.R[:, max(0, w - activity_weeks):w].sum(axis=1)
            score = np.where(ok, Cw * 100.0 + np.clip(Rw, -100.0, 100.0), -1e9)
            k = int(np.argmax(score))
            why = "idle fallback (most active qualified config)"
        else:
            k, sc, why = WF.choose(pv, w, inc if inc is not None else None, margin=margin)
        assign.append(k)
        reasons.append(why)
        inc = k
        if pv.C[k, w] > 0:
            last_trade_w = w
    return assign, reasons


def rows_for(pool, mask, assign):
    fw = WF.FIRST_TRADE_IDX
    a = np.asarray(assign, np.int64)
    sel = mask & (pool.wk >= fw) & (a[np.clip(pool.wk, 0, len(a) - 1)] == pool.cfg)
    idx = np.nonzero(sel)[0]
    return dict(t_in=pool.t_in[idx], t_out=pool.t_out[idx], r=pool.r[idx],
                r0=pool.r0[idx], mult=pool.mult[idx], px=pool.px[idx],
                side=pool.side[idx], week=pool.wk[idx], idx=idx)


def next_week_choice(pv, assign, w_next: int, idle_weeks: int,
                     margin: float | None = None):
    inc = assign[-1]
    last_trade_w = -999
    for w, k in enumerate(assign):
        if w < len(WF.WEEKS) and pv.C[k, w] > 0:
            last_trade_w = w
    if idle_weeks and w_next - last_trade_w >= idle_weeks:
        ok = WF.gate(pv, w_next)
        Cw = pv.C[:, max(0, w_next - ACTIVITY_WEEKS):w_next].sum(axis=1)
        Rw = pv.R[:, max(0, w_next - ACTIVITY_WEEKS):w_next].sum(axis=1)
        score = np.where(ok, Cw * 100.0 + np.clip(Rw, -100.0, 100.0), -1e9)
        k = int(np.argmax(score))
        if score[k] > -1e8:
            return k, 0.0, "idle fallback (most active qualified config)"
    return WF.choose(pv, w_next, inc, margin=margin)


# --------------------------------------------------------------- reports
def _print_metrics(title, led, extra=""):
    print(f"  {title:38s} net {led['net_pct']:+7.2f}%  withdrawn {led['withdrawn']:9.2f}  "
          f"min eq {led['min_equity']:9.2f}/{led['floor']:7.0f}  "
          f"12% {'PASS' if led['pass_total'] else 'FAIL'}  "
          f"5% {'PASS' if led['pass_daily'] else 'FAIL'}  "
          f"pos months {led['positive_months']:2d}/{led['months']}  "
          f"worst day {led['worst_day']:+5.2f}%  gap {led['max_gap_days']:4.1f}d{extra}"
          , flush=True)


def run_batch(pool, mask, out_dir: Path):
    pv = view_mask(pool, mask)
    # reference stream: original rules (margin 0.15, no idle fallback)
    assign_std, _ = assign_weekly(pv, idle_weeks=0, margin=0.15)
    rows_std = rows_for(pool, mask, assign_std)
    print(f"\n=== BTCUSD weekly walk-forward refit, A12 Mon-Fri, profile {PROFILE_NAME} ===")
    print(PROFILE["label"])
    print("\nA) ORIGINAL reference: profits stay in the account (no payout reset, fixed 0.5% risk)")
    for acct in SIZES:
        led = SGB.sgb_ledger(SYM, rows_std, SGB.SgbRules(account=acct, payout=False,
                                                          risk_pct=0.5))
        _print_metrics(f"account {acct:,.0f} USD", led)
    print("\nB) ORIGINAL reference: SGB rules, fixed 0.5% risk (payout every 14 days, 12% total / 5% daily)")
    for acct in SIZES:
        led = SGB.sgb_ledger(SYM, rows_std, SGB.SgbRules(account=acct, risk_pct=0.5))
        _print_metrics(f"account {acct:,.0f} USD", led)
    if PROFILE_NAME == "original":
        log = [dict(week=w, week_start=str(WF.WEEKS[w].date()), label=WF.LABELS[w],
                    cfg_std=int(assign_std[w])) for w in range(len(WF.WEEKS))]
    else:
        assign_fix, why_fix = assign_weekly(pv, idle_weeks=PROFILE["idle_weeks"],
                                            margin=PROFILE["margin"])
        rows_fix = rows_for(pool, mask, assign_fix)
        print("\nC) RECOMMENDED defaults: 12% fix (risk 0.3% above initial / 0.2% below, "
              "1% floor guard -> 0.1% survival), refit margin 0.05, idle fallback, "
              "3% monthly profit lock, 5% daily stop")
        for acct in SIZES:
            rules = SGB.SgbRules(account=acct, risk_pct=PROFILE["risk_pct"],
                                 risk_below_initial_pct=PROFILE["risk_low_pct"],
                                 floor_buffer_pct=PROFILE["floor_buffer_pct"],
                                 floor_guard_risk_pct=PROFILE["floor_guard_risk_pct"],
                                 month_lock_pct=PROFILE["month_lock_pct"])
            led = SGB.sgb_ledger(SYM, rows_fix, rules)
            _print_metrics(f"account {acct:,.0f} USD", led)
        log = []
        for w in range(len(WF.WEEKS)):
            log.append(dict(week=w, week_start=str(WF.WEEKS[w].date()), label=WF.LABELS[w],
                            cfg_std=int(assign_std[w]), cfg_fixed=int(assign_fix[w]),
                            reason_fixed=why_fix[w]))
    out_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(log).to_csv(out_dir / "weekly_refit_log.csv", index=False)
    print(f"\nweekly refit log: {out_dir / 'weekly_refit_log.csv'}")


def config_text(cfg, week_str: str, idx: int, why: str) -> str:
    if PROFILE_NAME == "original":
        head = [
            '# BTCUSD - SP2L + S/R, arm "A12 Mon-Fri only"',
            "# ORIGINAL +138.3% weekly-refit version (old prop ledger label; real",
            "# no-payout ledger for the same logic = +158.65%, SGB fixed 0.5% = +87.67%).",
            "# Fixed 0.5% risk. This file does NOT use the 12% fix risk scaling.",
            f"# Weekly walk-forward refit for week starting {week_str} (UTC Monday)",
            f"# config index {idx} of {N_COARSE + N_REFINE}, reason: {why}",
            "# Generated by btcusd_sp2l_a12.py --mode update --profile original",
        ]
    else:
        head = [
            '# BTCUSD - SP2L + S/R, arm "A12 Mon-Fri only"',
            "# RECOMMENDED SGB defaults: 12% fix (risk 0.3% above initial, 0.2% below,",
            "# 1% floor guard -> 0.1% survival), refit margin 0.05, 4-week idle fallback,",
            "# 3% monthly profit lock, 5% daily stop, static 12% total.",
            f"# Weekly walk-forward refit for week starting {week_str} (UTC Monday)",
            f"# config index {idx} of {N_COARSE + N_REFINE}, reason: {why}",
            "# Generated by btcusd_sp2l_a12.py --mode update --profile sgb_fix",
        ]
    L = head + [""]
    keys = ["pgap_atr", "spike_mult", "sl_mode", "use_lowerlow_sl", "swing_depth",
            "atr_period", "atr_mult", "max_sl_atr", "tp_r", "partial_1r", "be_1r",
            "entry_immediately", "pending_bars", "limit_offset_atr", "use_second_entry",
            "second_frac", "second_mult", "second_confirm", "use_candle_color",
            "use_trend", "max_opposite", "use_ema", "ema_len", "use_adx", "adx_len",
            "min_adx", "use_adx_rising", "sr_on", "sr_mode", "sr_tf", "sr_before",
            "sr_after", "sr_min_strength", "sr_buffer_atr", "sr_cluster"]
    d = asdict(cfg)
    for k in keys:
        if k in d:
            L.append(f"{k}={d[k]}")
    L += [
        f"sess_start={cfg.sess_start}",
        f"sess_end={cfg.sess_end}",
        "weekday_filter=mon_fri",
        f"risk_pct={PROFILE['risk_pct']}",
        f"risk_low_pct={PROFILE['risk_low_pct']}",
        f"floor_buffer_pct={PROFILE['floor_buffer_pct']}",
        f"floor_guard_risk_pct={PROFILE['floor_guard_risk_pct']}",
        "daily_stop_pct=5.0",
        "total_loss_pct=12.0",
        f"month_lock_pct={PROFILE['month_lock_pct']}",
        "min_hold_bars=0",
        "min_partial_bars=0",
        "",
    ]
    return "\n".join(L)


def run_update(pool, mask, out_dir: Path):
    pv = view_mask(pool, mask)
    assign, _ = assign_weekly(pv, idle_weeks=PROFILE["idle_weeks"],
                              margin=PROFILE["margin"])
    w_next = len(WF.WEEKS)
    k, score, why = next_week_choice(pv, assign, w_next, PROFILE["idle_weeks"],
                                     margin=PROFILE["margin"])
    next_monday = WF.LAST_WEEK + pd.Timedelta(weeks=1)
    week_str = str(next_monday.date())
    cfg = pool.cfgs[int(k)]
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg_name = f"BTCUSD_A12{PROFILE['suffix']}_config.txt"
    weekly_name = f"BTCUSD_A12{PROFILE['suffix']}_weekly.csv"
    cfg_path = out_dir / cfg_name
    weekly_path = out_dir / weekly_name
    cfg_path.write_text(config_text(cfg, week_str, int(k), why))
    rows = []
    if weekly_path.exists():
        for ln in weekly_path.read_text().splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            rows.append(ln)
    rows = [r for r in rows if not r.startswith(week_str)]
    rows.append(f"{week_str},{cfg_name}")
    rows.sort()
    weekly_path.write_text(
        "# week_start (UTC Monday),config file in MQL5/Files\n"
        f"# updated {time.strftime('%Y-%m-%d %H:%M')} UTC by weekly optimizer "
        f"(profile {PROFILE_NAME})\n" + "\n".join(rows) + "\n")
    print(f"\n=== update mode: profile {PROFILE_NAME}, next week {week_str} ===")
    print(f"chosen config index {int(k)} (score {score:.4f}, {why})")
    print(f"wrote {cfg_path}")
    print(f"wrote {weekly_path}")
    print("Copy both files to MQL5/Files (MT5 EA), or copy the values into Pine inputs.")


def main():
    global PROFILE, PROFILE_NAME
    ap = argparse.ArgumentParser(description="BTCUSD SP2L + S/R weekly optimizer")
    ap.add_argument("--data", required=True, help="M5 OHLCV .parquet or .csv in UTC")
    ap.add_argument("--mode", choices=["batch", "update"], default="batch")
    ap.add_argument("--profile", choices=["sgb_fix", "original"], default="sgb_fix",
                    help="sgb_fix = recommended SGB defaults; original = the "
                         "+138.3%% weekly-refit version with fixed 0.5%% risk")
    ap.add_argument("--out-dir", default="", help="folder for output files "
                    "(default: script folder for sgb_fix, ./a12_original for original)")
    ap.add_argument("--cache-dir", default="", help="pool cache folder (default: <out-dir>/cache)")
    ap.add_argument("--rebuild", action="store_true", help="ignore saved pool cache and rebuild")
    args = ap.parse_args()
    PROFILE_NAME = args.profile
    PROFILE = PROFILES[PROFILE_NAME]

    t0 = time.time()
    df = load_bars(args.data)
    print(f"bars: {len(df)}  {df.index.min()} .. {df.index.max()}", flush=True)
    D.set_m5(df)
    WF.init_calendar(df.index.max().value)
    ST.context(SYM)  # builds indicators on the loaded data
    if args.out_dir:
        out_dir = Path(args.out_dir).expanduser().resolve()
    elif PROFILE["out_sub"]:
        out_dir = (HERE / PROFILE["out_sub"]).resolve()
    else:
        out_dir = HERE
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = Path(args.cache_dir).expanduser().resolve() if args.cache_dir else out_dir / "cache"
    pool, fp = load_or_build_pool(cache_dir, rebuild=args.rebuild)
    mask = a12_mask(pool)
    print(f"filter A12 Mon-Fri: keeps {int(mask.sum())}/{len(mask)} pool trades", flush=True)
    if not mask.any():
        raise SystemExit("no A12 trades in the pool")
    if args.mode == "batch":
        run_batch(pool, mask, out_dir)
    else:
        run_update(pool, mask, out_dir)
    print(f"done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
