"""Short Bursts L1L2 R4 (docs/Short_Bursts_L1L2_ChangeNote_R4_2026-12-20.md): the weekly MACD histogram veto
(V1-V8), EMA confluence (C1-C8), the Qualified -> Primed rename (R1-R4), the stochastic period split (SP1-SP3)
and the integration cases (I1-I3). The turn fixtures T1-T9 are in test_short_bursts_turn.py (they replace its R2
cases); I4 is the rest of the suite and I5 the queue reset, which is a job step and not a unit test.

Rule 3 as built (Satwik, 2026-12-20): the note's conviction levels do not exist in the code, so EMA confluence takes a
tier-B L2 pass from Developing to Primed instead; C5-C8 and I3 are written against that mapping, not conviction.
"""

import json
import re

import pandas as pd
import pytest

from src.data_engine import resample_ohlcv, stochastic
from src.setups import momentum_continuation, short_bursts
from src.setups.short_bursts import combine as sb_combine
from src.setups.short_bursts import gates
from src.setups.short_bursts.combine import (
    STATUS_DEVELOPING,
    STATUS_MONITORED,
    STATUS_PRIMED,
    evaluate_short_bursts,
    status_for,
)
from src.setups.short_bursts.gates import add_short_bursts_indicators, completed_weekly
from src.setups.short_bursts.l2 import L2_FAIL, L2_PASS
from src.setups.short_bursts.rules_engine import (
    L1_FAIL,
    L1_PASS,
    ema_confluence,
    evaluate_stock,
    weekly_macd_veto,
)
from src.setups.short_bursts.status_mapping import BADGE_CLASS, BADGE_EMA_CONFLUENCE, badges
from tests.sb_frames import et, prices, trading_days, walk
from tests.test_short_bursts_combine import (
    SB,
    WATCHLIST,
    page_html,
    run_dashboard,
    stored_row,
    watchlist_tickers,
)
from tests.test_short_bursts_r3 import MACD_CONTRACTING, row_df


def l1(**changes):
    return evaluate_stock("XYZ", row_df(**changes))


# --- V1-V8: the weekly MACD histogram veto ---------------------------------------------------------------

@pytest.mark.parametrize(
    "w2, w1, veto",
    [
        (-3.0, -5.0, True),   # V1 expanding negative
        (-5.0, -3.0, False),  # V2 contracting negative
        (-3.0, -3.0, False),  # V3 flat negative
        (5.0, 3.0, False),    # V4 positive and declining
        (1.0, -0.5, True),    # V5 crossing zero into negative
        (-1.0, 0.0, False),   # V6 at zero
        (None, None, False),  # V7 not enough history
        (float("nan"), -2.0, False),  # one bar missing is also "not computable"
    ],
    ids=["V1", "V2", "V3", "V4", "V5", "V6", "V7", "V7-one-missing"],
)
def test_veto_rule(w2, w1, veto):
    assert weekly_macd_veto(w1, w2) is veto


def test_v1_through_l1_fails_with_the_logged_pieces():
    result = l1(sb_macd_h1=-5.0, sb_macd_h2=-3.0)
    d = result.diagnostics
    assert result.l1_state == L1_FAIL and "weekly_macd" in d["fail_reasons"]
    assert (d["weekly_macd_veto"], d["sb_weekly_macd_gate"], d["macd_hist_w1"], d["macd_hist_w2"]) == (True, False, -5.0, -3.0)


def test_v8_the_veto_alone_fails_l1():
    result = l1(sb_macd_h1=-8.0, sb_macd_h2=-5.0)
    assert result.l1_state == L1_FAIL and result.diagnostics["fail_reasons"] == ["weekly_macd"]
    assert l1().l1_state == L1_PASS  # the same row without the veto passes: every other gate holds


def test_v7_without_macd_history_there_is_no_veto():
    d = l1(sb_macd_h1=None, sb_macd_h2=None).diagnostics
    assert d["weekly_macd_veto"] is False and d["sb_weekly_macd_gate"] is True and d["fail_reasons"] == []


def test_the_veto_can_be_switched_off(monkeypatch):
    from src.setups.short_bursts import rules_engine
    monkeypatch.setattr(rules_engine, "SB_L1_WEEKLY_MACD_VETO", False)
    result = l1(sb_macd_h1=-8.0, sb_macd_h2=-5.0)
    assert result.l1_state == L1_PASS and result.diagnostics["weekly_macd_veto"] is False


def test_fail_reasons_are_listed_in_the_notes_order():
    d = l1(sb_wk_d=60.0, sb_atr_pct=1.0, sb_below_ema21_pct=1.0, sb_k=60.0, sb_k_prev=61.0,
           sb_macd_h1=-5.0, sb_macd_h2=-3.0).diagnostics
    assert d["fail_reasons"] == ["weekly", "atr", "stretch", "daily", "turn", "weekly_macd"]


def test_the_veto_reads_the_completed_weekly_bars_only():
    days = trading_days("2026-11-25", 330)  # Wednesday: the 27th's week is still open
    df = prices(walk(330, seed=11, drift=-0.002), days)
    row = add_short_bursts_indicators(df, now=et("2026-11-25T17:00")).iloc[-1]
    from src.data_engine import macd_hist
    done = completed_weekly(df)["close"]
    expected = macd_hist(done, *gates.SB_L2_MACD_PARAMS)
    assert [row["sb_macd_h1"], row["sb_macd_h2"]] == pytest.approx([expected.iloc[-1], expected.iloc[-2]])


# --- C1-C8: EMA confluence -------------------------------------------------------------------------------

@pytest.mark.parametrize(
    "emas, expected",
    [
        (["daily_ema50", "weekly_ema200"], True),   # C1
        (["daily_ema50", "daily_ema200"], False),   # C2
        (["weekly_ema50"], False),                  # C3
        ([], False),                                # C4
        (None, False),
        (["weekly_ema50", "daily_ema200"], True),
    ],
    ids=["C1", "C2", "C3", "C4", "C4-none", "C1-other-pair"],
)
def test_confluence_needs_a_daily_and_a_weekly_ema(emas, expected):
    assert ema_confluence(emas) is expected


CONFLUENT = {"sb_dist_ema200_pct": -1.0, "sb_wk_ema50_dist_pct": 2.0}  # daily EMA200 and weekly EMA50 within 3%
TIER_B = {"sb_below_ema21_pct": 7.0, "sb_peak_below_ema21_pct": 7.0}  # no capitulation, under 8% below EMA21


def evaluated(**changes):
    """Short Bursts end to end on a stored-row frame: L1 passes (tier B), L2 passes on the MACD bucket."""
    return evaluate_short_bursts("XYZ", row_df(**{**TIER_B, **MACD_CONTRACTING, **changes}))


def test_c1_c2_c3_the_flag_is_logged_from_the_proximity_list():
    d = evaluated(**CONFLUENT).diagnostics
    assert d["ema_proximity_emas"] == ["weekly_ema50", "daily_ema200"] and d["ema_confluence"] is True
    d = evaluated(sb_dist_ema200_pct=-1.0, sb_dist_ema50_pct=-2.0).diagnostics  # C2: both daily
    assert d["ema_proximity_emas"] == ["daily_ema50", "daily_ema200"] and d["ema_confluence"] is False
    d = evaluated(sb_wk_ema50_dist_pct=2.0, sb_below_ema21_pct=7.0).diagnostics  # C3: weekly only
    assert d["ema_proximity_emas"] == ["weekly_ema50"] and d["ema_confluence"] is False


@pytest.mark.parametrize(
    "l2, tier, confluence, expected",
    [
        (L2_PASS, "B", True, STATUS_PRIMED),        # C5 (was Developing; the note's Low -> Moderate boost)
        (L2_PASS, "B", False, STATUS_DEVELOPING),   # C8 no promotion without confluence
        (L2_PASS, "A", True, STATUS_PRIMED),        # C6/C7 tier A is Primed already - confluence cannot lower or double it
        (L2_PASS, "A", False, STATUS_PRIMED),
        (L2_FAIL, "B", True, STATUS_MONITORED),     # confluence never rescues a failed L2
        (L2_FAIL, "A", True, STATUS_MONITORED),
    ],
    ids=["C5", "C8", "C6-C7-confluence", "C6-C7-plain", "no-l2-pass-B", "no-l2-pass-A"],
)
def test_status_with_confluence(l2, tier, confluence, expected):
    assert status_for(l2, tier, confluence) == expected


def test_i3_etn_like_confluence_promotes_a_tier_b_row_to_primed():
    result = evaluated(**CONFLUENT)
    d = result.diagnostics
    assert (result.l1.l1_state, d["stretch_tier"], d["l1_path"]) == (L1_PASS, "B", "A+B")
    assert (result.l2.result, d["ema_confluence"]) == (L2_PASS, True)
    assert result.status == STATUS_PRIMED and d["ema_confluence_promoted"] is True
    assert d["stretch_tier"] == "B"  # the tier is not changed by the promotion
    plain = evaluated()  # the same row without confluence stays Developing (the old rules' answer)
    assert plain.status == STATUS_DEVELOPING and plain.diagnostics["ema_confluence_promoted"] is False
    assert "conviction" not in d and "conviction_pre_boost" not in d  # no conviction level exists
    json.dumps(short_bursts.serialize(result), allow_nan=False)


def test_a_tier_a_row_with_confluence_is_primed_but_not_promoted_by_it():
    d = evaluated(**CONFLUENT, sb_below_ema21_pct=9.0, sb_peak_below_ema21_pct=9.0).diagnostics
    assert (d["stretch_tier"], d["sb_status"], d["ema_confluence_promoted"]) == ("A", STATUS_PRIMED, False)


def test_a_failed_l1_row_is_logged_with_its_confluence_and_stays_monitored():
    result = evaluated(**CONFLUENT, sb_macd_h1=-8.0, sb_macd_h2=-5.0)  # the weekly veto fails L1
    assert result.l1.l1_state == L1_FAIL and result.status == STATUS_MONITORED
    assert result.diagnostics["ema_confluence"] is True and result.diagnostics["ema_confluence_promoted"] is False


# --- the EMA Confluence badge (the existing row-badge hook) -----------------------------------------------

def test_the_badge_is_on_graded_rows_with_confluence_only():
    primed = short_bursts.serialize(evaluated(**CONFLUENT))
    assert short_bursts.SETUP.badge_for(primed) == [(BADGE_EMA_CONFLUENCE, BADGE_CLASS)] == [("EMA Confluence", "sd-badge")]
    assert badges(short_bursts.serialize(evaluated())) == []  # Developing, no confluence
    monitored = {**primed, "status": STATUS_MONITORED}  # a Monitored row never wears it
    assert badges(monitored) == []
    developing = {**primed, "status": STATUS_DEVELOPING}
    assert badges(developing) == [("EMA Confluence", "sd-badge")]
    assert badges({"status": STATUS_PRIMED, "diagnostics": {}}) == badges({"status": STATUS_PRIMED}) == []  # an old row


def test_the_badge_is_not_inline_row_text():
    stored = short_bursts.serialize(evaluated(**CONFLUENT))
    assert "Confluence" not in short_bursts.SETUP.reason_for(stored)[0]


def test_the_badge_renders_on_the_dashboard_row(tmp_path, monkeypatch):
    t = watchlist_tickers()
    with_it = stored_row(t[0], STATUS_PRIMED, L2_PASS, "weak", reasons=["cpr"], tier="B")
    with_it["diagnostics"]["ema_confluence"] = True
    without = stored_row(t[1], STATUS_PRIMED, L2_PASS, "weak", reasons=["cpr"], tier="A")
    at, _ = run_dashboard(tmp_path, monkeypatch, [with_it, without])
    html = page_html(at)
    assert html.count('<div class="sd-badge">EMA Confluence</div>') == 1
    first_row = html[html.index(t[0]):html.index(t[1])]
    assert "EMA Confluence" in first_row


# --- R1-R4: Qualified -> Primed ----------------------------------------------------------------------------

def test_r1_short_bursts_status_is_primed():
    assert STATUS_PRIMED == "PRIMED" and evaluated(sb_below_ema21_pct=9.0, sb_peak_below_ema21_pct=9.0).status == "PRIMED"
    assert sb_combine.status_for(L2_PASS, "A") == "PRIMED"
    assert not hasattr(sb_combine, "STATUS_QUALIFIED")


def test_r2_momentum_continuation_status_is_primed():
    from src.setups.momentum_continuation import rules_engine as mc
    assert mc.STATUS_PRIMED == "PRIMED" and not hasattr(mc, "STATUS_QUALIFIED")
    from src.setups.momentum_continuation.status_mapping import STATUS_TO_GROUP
    assert STATUS_TO_GROUP["PRIMED"] == "primed" and "QUALIFIED" not in STATUS_TO_GROUP
    assert momentum_continuation.SETUP.id == "momentum_continuation"


def test_r3_dashboard_headers_say_primed(tmp_path, monkeypatch):
    t = watchlist_tickers()
    rows = [stored_row(t[0], STATUS_PRIMED, L2_PASS, "weak", reasons=["cpr"], tier="A")]
    at, _ = run_dashboard(tmp_path, monkeypatch, rows)
    html = page_html(at)
    markdown = "\n".join(str(m.value) for m in at.markdown)
    assert "1 Primed" in html and "Primed (1)" in markdown
    assert not re.search(r"qualified", html + markdown, re.IGNORECASE)


def test_r3_the_empty_section_says_primed(tmp_path, monkeypatch):
    t = watchlist_tickers()
    rows = [stored_row(t[0], STATUS_DEVELOPING, L2_PASS, "weak", reasons=["cpr"], tier="B")]
    at, _ = run_dashboard(tmp_path, monkeypatch, rows)
    assert any("No primed stocks in this scan." in str(c.value) for c in at.caption)


def test_r4_primed_sorts_like_the_old_qualified_section(tmp_path, monkeypatch):
    t = watchlist_tickers()
    rows = [stored_row(t[i], STATUS_PRIMED, L2_PASS, "weak", reasons=["cpr"], tier="A") for i in (2, 0, 1)]
    at, _ = run_dashboard(tmp_path, monkeypatch, rows)
    assert re.findall(r'sd-row-ticker"[^>]*>(\w+)<', page_html(at)) == [t[0], t[1], t[2]]


def test_rows_stored_before_the_rename_still_land_in_the_primed_section(tmp_path, monkeypatch):
    t = watchlist_tickers()
    legacy = stored_row(t[0], STATUS_PRIMED, L2_PASS, "weak", reasons=["cpr"], tier="A")
    legacy["ui_group"], legacy["status"] = "qualified", "QUALIFIED"  # as written before 2026-12-20
    at, _ = run_dashboard(tmp_path, monkeypatch, [legacy], pinned=[(SB, t[0], "qualified")])
    assert "1 Primed" in page_html(at)


def test_legacy_group_ids_are_mapped_and_everything_else_is_left_alone():
    from src.status_groups import GROUP_PRIMED, normalize_group
    assert normalize_group("qualified") == normalize_group("primed") == GROUP_PRIMED
    assert normalize_group("developing") == "developing" and normalize_group(None) is None


def test_the_job_summary_line_says_primed(capsys):
    from src.setups.short_bursts.side_outputs import summary_line
    line = summary_line({"A": {"status": "PRIMED"}, "B": {"status": "DEVELOPING"}}, 0)
    assert "1 Primed, 1 Developing, 0 Monitored" in line and "Qualified" not in line


# --- SP1-SP3: the stochastic period split -------------------------------------------------------------------

def sp_frame():
    days = trading_days("2026-11-27", 320)
    df = prices(walk(320, seed=5, drift=-0.001, sigma=0.02), days, wick=0.02)
    return df, add_short_bursts_indicators(df, now=et("2026-11-30T10:00"))


def test_sp_config():
    assert (gates.SB_STOCH_DAILY_PERIOD, gates.SB_STOCH_WEEKLY_PERIOD) == (7, 14)
    assert (gates.SB_STOCH_K_SMOOTH, gates.SB_STOCH_D_SMOOTH) == (3, 3)
    assert not hasattr(gates, "SB_STOCH")


def test_sp1_daily_k_uses_period_7():
    _, out = sp_frame()
    expected = stochastic(out.drop(columns=[c for c in out.columns if c.startswith("sb_")]), 7, 3, 3)[0]
    assert out["sb_k"].iloc[-1] == pytest.approx(expected.iloc[-1])
    assert out["sb_k"].iloc[-1] != pytest.approx(stochastic(out, 14, 3, 3)[0].iloc[-1])


def test_sp2_weekly_k_uses_period_14():
    _, out = sp_frame()
    weekly = completed_weekly(out.drop(columns=[c for c in out.columns if c.startswith("sb_")]))
    k14, d14 = stochastic(weekly, 14, 3, 3)
    row = out.iloc[-1]
    assert row["sb_wk_k"] == pytest.approx(k14.iloc[-1]) and row["sb_wk_d"] == pytest.approx(d14.iloc[-1])
    assert row["sb_wk_k2"] == pytest.approx(k14.iloc[-2]) and row["sb_wk_k3"] == pytest.approx(k14.iloc[-3])
    assert row["sb_wk_k"] != pytest.approx(stochastic(weekly, 7, 3, 3)[0].iloc[-1])


def test_sp3_daily_and_weekly_differ_on_the_same_prices():
    df, out = sp_frame()
    weekly_as_daily = stochastic(resample_ohlcv(df, "W-FRI"), 7, 3, 3)[0]  # what the weekly was before this note
    assert out.iloc[-1]["sb_wk_k"] != pytest.approx(weekly_as_daily.iloc[-2])  # last completed week is the second-last or last bar
    assert out.iloc[-1]["sb_k"] != pytest.approx(out.iloc[-1]["sb_wk_k"])


# --- I1, I2: integration --------------------------------------------------------------------------------------

def test_i1_alb_like_a_tiny_rise_at_the_floor_passes_l1():
    result = l1(sb_k=9.90, sb_k_prev=9.85, sb_k_prev2=12.0, sb_macd_h1=-3.0, sb_macd_h2=-5.0,
                sb_wk_k=15.0, sb_wk_k2=12.0, sb_wk_k3=18.0)
    assert result.l1_state == L1_PASS and result.diagnostics["sb_turn_source"] == "both"
    # the old rules needed +2.0 points (or a halving fall) and would have failed this one on the turn
    assert result.diagnostics["sb_daily_dk_now"] == pytest.approx(0.05)


def test_i2_agco_like_expanding_red_fails_on_the_weekly_macd_only():
    result = l1(sb_macd_h1=-8.0, sb_macd_h2=-5.0)  # the daily and weekly turns both pass
    d = result.diagnostics
    assert d["sb_turn_ok"] is True and result.l1_state == L1_FAIL and d["fail_reasons"] == ["weekly_macd"]


def test_every_r4_logged_field_is_written_and_json_safe():
    stored = short_bursts.serialize(evaluated(**CONFLUENT))
    d = stored["diagnostics"]
    for name in ("weekly_macd_veto", "sb_weekly_macd_gate", "macd_hist_w1", "macd_hist_w2", "ema_confluence",
                 "ema_confluence_promoted", "ema_proximity_emas"):
        assert name in d, name
    assert stored["status"] == STATUS_PRIMED and stored["ui_group"] == "primed"
    json.dumps(stored, allow_nan=False)


def test_not_evaluable_rows_carry_the_new_fields_as_null():
    result = evaluate_stock("XYZ", row_df(sb_wk_bars=29))
    d = result.diagnostics
    assert (d["weekly_macd_veto"], d["sb_weekly_macd_gate"], d["ema_confluence"]) == (None, None, None)
    assert WATCHLIST  # (imported for the dashboard helpers above)
