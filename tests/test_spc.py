"""SPC 監控工具的 4 層驗證"""
import json
import random
from pathlib import Path

import pytest

from spc_monitor import analyze, check_rules, control_limits, load_data

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
OCAP = json.loads((ROOT / "ocap.json").read_text(encoding="utf-8"))
RULES = CONFIG["rules"]


# ===== 第 1 層：情境資料 → 放入的異常都要被找到，正常的設備不能誤判 =====
@pytest.fixture(scope="module")
def results(tmp_path_factory):
    out = tmp_path_factory.mktemp("out")
    res, issues = analyze(ROOT / "sample_data" / "equipment_data.csv", CONFIG, OCAP, out, charts=False)
    return {(r["tool"], r["parameter"]): r for r in res}, issues


def first_hit(result, rule):
    return next(e["index"] + 1 for e in result["events"] if e["rule"] == rule)


def test_normal_tools_have_no_violation(results):
    res, _ = results
    for key in [("EQP-A", "chamber_temp"), ("EQP-A", "chamber_pressure"), ("EQP-B", "chamber_pressure")]:
        assert res[key]["events"] == []


def test_spike_detected_exactly(results):
    res, _ = results
    assert first_hit(res[("EQP-C", "chamber_temp")], "R1") == 121


def test_drift_detected_after_start(results):
    res, _ = results
    r = res[("EQP-B", "chamber_temp")]
    assert all(e["index"] + 1 >= 141 for e in r["events"])
    assert first_hit(r, "R4") < first_hit(r, "R1")       # 趨勢規則比超出界限更早發現


def test_shift_detected_after_start(results):
    res, _ = results
    r = res[("EQP-C", "chamber_pressure")]
    assert all(e["index"] + 1 >= 151 for e in r["events"])
    assert first_hit(r, "R2") < first_hit(r, "R1")


def test_data_quality_issues_reported(results):
    _, issues = results
    types = sorted(i["type"] for i in issues)
    assert types == ["duplicate", "missing", "non_numeric"]


# ===== 第 2 層：手算小例子 =====
def test_control_limits_hand_calculation():
    # 平均 = (10+12+11+13+12)/5 = 11.6
    # 移動全距 = |12-10|, |11-12|, |13-11|, |12-13| = 2, 1, 2, 1 → 平均 1.5
    # σ = 1.5 / 1.128 = 1.3298 → UCL = 11.6 + 3 × 1.3298 = 15.589
    lim = control_limits([10, 12, 11, 13, 12])
    assert lim["cl"] == pytest.approx(11.6)
    assert lim["sigma"] == pytest.approx(1.5 / 1.128)
    assert lim["ucl"] == pytest.approx(15.5894, abs=1e-3)
    assert lim["lcl"] == pytest.approx(7.6106, abs=1e-3)


@pytest.mark.parametrize("values, rule, expected", [
    ([0, 0, 3.5, 0, -3.2], "R1", [2, 4]),                                    # 超出 ±3σ
    ([0.5] * 9 + [-0.5], "R2", [8]),                                          # 第 9 點連續同側
    ([-1, -0.5, 0, 0.2, 0.4, 0.6, 0.1], "R3", [5]),                           # 連續 6 點上升
    ([0, 2.5, 0, 2.2, 0], "R4", [3]),                                         # 3 點中 2 點超過 2σ
])
def test_rules_hand_examples(values, rule, expected):
    assert check_rules(values, 0, 1, RULES)[rule] == expected


# ===== 第 3 層：大量正常資料 → 誤報率要符合統計理論 =====
THEORY = {
    "R1": 0.0026998,          # 常態分布超出 ±3σ 的機率
    "R2": 2 / 2 ** 9,         # 連續 9 點同側：2 × (1/2)^9
    "R3": 2 / 720,            # 連續 6 點嚴格遞增或遞減：2 ÷ 6!
    "R4": 0.0030584,          # 3 點中 2 點超過同側 2σ
}


def test_false_alarm_rate_matches_theory():
    rng = random.Random(0)
    values = [rng.gauss(0, 1) for _ in range(300_000)]
    hits = check_rules(values, 0, 1, RULES)
    for rule, p in THEORY.items():
        rate = len(hits[rule]) / len(values)
        print(f"{rule}: 實際 {rate:.5f} / 理論 {p:.5f}")
        assert rate == pytest.approx(p, rel=0.1), f"{rule}: {rate:.5f} vs {p:.5f}"


# ===== 第 4 層：邊界情況 =====
def test_value_exactly_on_limit_is_not_violation():
    assert check_rules([3.0], 0, 1, RULES)["R1"] == []      # 剛好等於 3σ 不算超出


def test_single_point_does_not_crash():
    hits = check_rules([0.1], 0, 1, RULES)
    assert all(v == [] for v in hits.values())


def test_column_mapping(tmp_path):
    csv_path = tmp_path / "real.csv"
    csv_path.write_text("TIME,EQP,LOT,SLOT,ITEM,TEMP_C\n"
                        "2026-01-01 00:00:00,T1,L1,1,temp,65.1\n", encoding="utf-8")
    cols = {"timestamp": "TIME", "tool": "EQP", "lot": "LOT", "wafer": "SLOT",
            "parameter": "ITEM", "value": "TEMP_C"}
    series, issues = load_data(csv_path, cols)
    assert series[("T1", "temp")][0]["value"] == 65.1 and issues == []