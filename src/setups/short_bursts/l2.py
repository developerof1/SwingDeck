"""Short Bursts L2, the confirmation: seller exhaustion (change notes
docs/Short_Bursts_L2_ChangeNote_R2_2026-12-14.md and docs/Short_Bursts_L1L2_ChangeNote_R3_2026-12-16.md). Pure logic, no I/O: `df` is the frame from
gates.add_short_bursts_indicators (completed sessions only), `l1_state` is tonight's L1 result.

L1 says the name is oversold, stretched and turning; L2 asks whether the selling has dried up. Four
buckets - volume exhaustion on down days, range compression against ATR14, where the closes sit
in the day's range, and the weekly MACD histogram contracting (R3) - combined by SB_L2_EXHAUST_MODE. Stateless: every run reads only the completed
bars of the evaluated session and the ones before it, and nothing is carried from an earlier night.
The buckets are only evaluated when L1 passes.
"""

from dataclasses import dataclass, field

import pandas as pd

from src.data_engine import atr
from src.setups.short_bursts.gates import (
    SB_ATR_N,
    SB_L2_CPR_N,
    SB_L2_CPR_THRESHOLD,
    SB_L2_EXHAUST_MODE,
    SB_L2_FLAT_BAR_CPR,
    SB_L2_LOG_DECIMALS,
    SB_L2_RANGE_SHORT_N,
    SB_L2_RANGE_THRESHOLD,
    SB_L2_VOL_LOOKBACK,
    SB_L2_VOL_MIN_DOWN_DAYS,
    SB_L2_VOL_MIN_RECENT,
    SB_L2_VOL_RECENT_N,
    SB_L2_VOL_THRESHOLD,
    SB_PRICE_TOLERANCE,
)
from src.setups.short_bursts.rules_engine import L1_NOT_EVALUABLE, L1_PASS, _finite

L2_PASS = "PASS"
L2_FAIL = "FAIL"
L2_NOT_EVALUABLE = "NOT_EVALUABLE"

# A bucket's own verdict is True, False or this (too little data to judge; counts as not passing).
BUCKET_NOT_EVALUABLE = "not_evaluable"

BUCKET_VOLUME = "volume"
BUCKET_RANGE = "range"
BUCKET_CPR = "cpr"
BUCKET_MACD_HIST = "macd_hist"


@dataclass
class L2Result:
    result: str
    pass_reasons: list = field(default_factory=list)  # the buckets that passed, only on a PASS
    # Each bucket's pieces; all None when the buckets were not evaluated (L1 did not pass).
    vol_ratio: float | None = None
    vol_pass: bool | str | None = None
    vol_recent_n_actual: int | None = None
    vol_total_down_days: int | None = None
    range_ratio: float | None = None
    range_pass: bool | str | None = None
    cpr_avg: float | None = None
    cpr_pass: bool | str | None = None
    macd_hist_pass: bool | str | None = None


def _logged(value: float | None) -> float | None:
    return None if value is None else round(value, SB_L2_LOG_DECIMALS)


# --- bucket 1: volume exhaustion ------------------------------------------------------------------

def down_day_volumes(df: pd.DataFrame) -> list[float]:
    """Volumes, oldest first, of the down days (close strictly below the prior session's close) among
    the last SB_L2_VOL_LOOKBACK sessions."""
    down = (df["close"] < df["close"].shift(1)).iloc[-SB_L2_VOL_LOOKBACK:]
    return df["volume"].iloc[-SB_L2_VOL_LOOKBACK:][down].astype(float).tolist()


def volume_ratio(recent: list, all_down: list) -> float | None:
    """Average volume of the recent down days over the average of all down days in the window. None
    when there are too few of either, or the volumes give no usable average."""
    if len(all_down) < SB_L2_VOL_MIN_DOWN_DAYS or len(recent) < SB_L2_VOL_MIN_RECENT:
        return None
    base = sum(all_down) / len(all_down)
    if not (_finite(base) and base > 0):
        return None
    ratio = sum(recent) / len(recent) / base
    return float(ratio) if _finite(ratio) else None


def volume_passes(ratio: float | None) -> bool | str:
    if ratio is None:
        return BUCKET_NOT_EVALUABLE
    return bool(ratio <= SB_L2_VOL_THRESHOLD + SB_PRICE_TOLERANCE)


# --- bucket 2: range compression ------------------------------------------------------------------

def true_range(df: pd.DataFrame) -> pd.Series:
    """max(High - Low, |High - prior Close|, |Low - prior Close|) per session."""
    prior = df["close"].shift(1)
    return pd.concat(
        [df["high"] - df["low"], (df["high"] - prior).abs(), (df["low"] - prior).abs()], axis=1
    ).max(axis=1)


def range_ratio(short_mean_tr, atr_value) -> float | None:
    """The short mean true range over ATR14; None without both, or with an ATR of zero."""
    if not (_finite(short_mean_tr) and _finite(atr_value) and atr_value > 0):
        return None
    return float(short_mean_tr / atr_value)


def range_passes(ratio: float | None) -> bool | str:
    if ratio is None:
        return BUCKET_NOT_EVALUABLE
    return bool(ratio <= SB_L2_RANGE_THRESHOLD + SB_PRICE_TOLERANCE)


def range_compression_ratio(df: pd.DataFrame) -> float | None:
    """Mean true range of the last SB_L2_RANGE_SHORT_N sessions over ATR14, on a frame holding at
    least SB_ATR_N + 1 sessions."""
    if len(df) < SB_ATR_N + 1:
        return None
    return range_ratio(true_range(df).iloc[-SB_L2_RANGE_SHORT_N:].mean(), atr(df, SB_ATR_N).iloc[-1])


# --- bucket 3: close position in range ------------------------------------------------------------

def close_position(high: float, low: float, close: float) -> float:
    """(Close - Low) / (High - Low); a flat bar counts as the middle."""
    if high == low:
        return SB_L2_FLAT_BAR_CPR
    return (close - low) / (high - low)


def average_close_position(df: pd.DataFrame) -> float | None:
    """The mean close position of the last SB_L2_CPR_N sessions; None with fewer sessions."""
    if len(df) < SB_L2_CPR_N:
        return None
    tail = df.iloc[-SB_L2_CPR_N:]
    values = [close_position(h, l, c) for h, l, c in zip(tail["high"], tail["low"], tail["close"])]
    average = sum(values) / len(values)
    return float(average) if _finite(average) else None


def cpr_passes(average: float | None) -> bool | str:
    if average is None:
        return BUCKET_NOT_EVALUABLE
    return bool(average >= SB_L2_CPR_THRESHOLD - SB_PRICE_TOLERANCE)


# --- bucket 4: weekly MACD histogram contraction --------------------------------------------------

def macd_hist_passes(h1, h2, h3) -> bool | str:
    """The weekly MACD histogram of the last three completed weeks (h1 the latest): it was negative three
    weeks ago and each bar since is strictly higher, i.e. less negative (crossing zero still counts).
    Not evaluable when any of the three is missing."""
    if not (_finite(h1) and _finite(h2) and _finite(h3)):
        return BUCKET_NOT_EVALUABLE
    return bool(h3 < 0 and h2 > h3 and h1 > h2)


# --- combination ----------------------------------------------------------------------------------

def combine_buckets(vol_pass, range_pass, cpr_pass, macd_hist_pass=None) -> tuple[str, list[str]]:
    """(L2 result, the buckets that passed - empty on a FAIL) under SB_L2_EXHAUST_MODE. A
    not-evaluable bucket counts as not passing."""
    verdicts = {BUCKET_VOLUME: vol_pass, BUCKET_RANGE: range_pass, BUCKET_CPR: cpr_pass}
    if macd_hist_pass is not None:  # the R3 bucket; left out (so the mode counts three) when not given
        verdicts[BUCKET_MACD_HIST] = macd_hist_pass
    passed = [name for name, verdict in verdicts.items() if verdict is True]
    needed = {"or": 1, "2of3": 2, "and": len(verdicts)}[SB_L2_EXHAUST_MODE]
    if len(passed) >= needed:
        return L2_PASS, passed
    return L2_FAIL, []


def evaluate_l2(df: pd.DataFrame, l1_state: str) -> L2Result:
    """L2 for the last completed session of `df`."""
    if df.empty or l1_state == L1_NOT_EVALUABLE:
        return L2Result(result=L2_NOT_EVALUABLE)
    if l1_state != L1_PASS:
        return L2Result(result=L2_FAIL)

    down = down_day_volumes(df)
    recent = down[-SB_L2_VOL_RECENT_N:]
    vol = volume_ratio(recent, down)
    rng = range_compression_ratio(df)
    cpr = average_close_position(df)
    vol_pass, range_pass, cpr_pass = volume_passes(vol), range_passes(rng), cpr_passes(cpr)
    last = df.iloc[-1]
    macd_pass = macd_hist_passes(last.get("sb_macd_h1"), last.get("sb_macd_h2"), last.get("sb_macd_h3"))
    result, reasons = combine_buckets(vol_pass, range_pass, cpr_pass, macd_pass)
    return L2Result(
        result=result, pass_reasons=reasons,
        vol_ratio=_logged(vol), vol_pass=vol_pass,
        vol_recent_n_actual=None if vol is None else len(recent), vol_total_down_days=len(down),
        range_ratio=_logged(rng), range_pass=range_pass,
        cpr_avg=_logged(cpr), cpr_pass=cpr_pass, macd_hist_pass=macd_pass,
    )
