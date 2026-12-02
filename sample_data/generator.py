"""設備感測資料產生器：產生模擬的設備 SPC 資料與情境說明"""
import argparse
import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

TOOLS = ["EQP-A", "EQP-B", "EQP-C"]
PARAMS = {                      # 參數：(目標值, 標準差)
    "chamber_temp": (65.0, 0.5),       # 腔體溫度 °C
    "chamber_pressure": (30.0, 0.3),   # 腔體壓力 mTorr
}
WAFERS_PER_LOT = 25
START_TIME = datetime(2026, 12, 1, 8, 0, 0)

# 情境：在第幾片之後放入什麼異常（片數從 1 開始）
SCENARIOS = [
    {"tool": "EQP-B", "parameter": "chamber_temp", "type": "drift", "start": 141,
     "note": "溫度從第 141 片起逐漸上升（漂移）"},
    {"tool": "EQP-C", "parameter": "chamber_pressure", "type": "shift", "start": 151,
     "note": "壓力從第 151 片起整體上移 1.5σ（中心偏移）"},
    {"tool": "EQP-C", "parameter": "chamber_temp", "type": "spike", "start": 121,
     "note": "溫度在第 121 片突然偏高 5σ（突發異常）"},
]


def make_value(rng, target, sigma, n, scenario):
    """產生第 n 片的數值；有情境時加上異常"""
    v = rng.gauss(target, sigma)
    if scenario:
        k = n - scenario["start"]          # 異常開始後的第幾片
        if scenario["type"] == "drift" and k >= 0:
            v += sigma * 0.12 * (k + 1)    # 每片多上升 0.12σ
        elif scenario["type"] == "shift" and k >= 0:
            v += sigma * 1.5
        elif scenario["type"] == "spike" and k == 0:
            v += sigma * 5
    return round(v, 3)


def main():
    parser = argparse.ArgumentParser(description="產生模擬的設備感測資料")
    parser.add_argument("--wafers", type=int, default=200, help="每台設備的晶圓數，預設 200")
    parser.add_argument("--seed", type=int, default=60, help="隨機種子，預設 60")
    parser.add_argument("--outdir", default="sample_data")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    rows = []
    for tool in TOOLS:
        for n in range(1, args.wafers + 1):
            lot = f"LOT-{(n - 1) // WAFERS_PER_LOT + 1:04d}"
            wafer = f"W{(n - 1) % WAFERS_PER_LOT + 1:02d}"
            ts = START_TIME + timedelta(minutes=3 * n)
            for param, (target, sigma) in PARAMS.items():
                sc = next((s for s in SCENARIOS if s["tool"] == tool and s["parameter"] == param), None)
                rows.append([ts.strftime("%Y-%m-%d %H:%M:%S"), tool, lot, wafer, param,
                             make_value(rng, target, sigma, n, sc)])

    # 刻意放入髒資料，測試資料品質檢查
    rows[10][5] = ""            # 缺值
    rows[21][5] = "ERR"         # 非數字
    rows.insert(40, list(rows[39]))   # 重複資料

    outdir = Path(args.outdir)
    outdir.mkdir(exist_ok=True)
    with open(outdir / "equipment_data.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["timestamp", "tool_id", "lot_id", "wafer_id", "parameter", "value"])
        writer.writerows(rows)
    (outdir / "scenarios.json").write_text(
        json.dumps({"dirty_rows": {"missing": 1, "non_numeric": 1, "duplicate": 1},
                    "scenarios": SCENARIOS}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已產生 {len(rows)} 筆資料到 {outdir / 'equipment_data.csv'}")


if __name__ == "__main__":
    main()