"""設備資料 SPC 監控工具：讀取資料 → 資料檢查 → 建立管制界限 → 規則判定 → OCAP 對應 → 報告與管制圖"""
import argparse
import csv
import json
from pathlib import Path

D2 = 1.128   # 移動全距（n=2）換算標準差的常數 d2

DISCLAIMER = [
    "> **說明**",
    "> - 本報告由工具讀取輸入資料後，依 SPC 規則自動計算產生，並非事先寫好的固定內容。",
    "> - 輸入資料為模擬資料，設備、參數與數值均為虛構。",
    "> - OCAP 處置內容為一般性範例，實際應由製程／設備工程師制定。",
]


# ===== 1. 讀取與資料檢查 =====
def load_data(path, cols):
    """讀取 CSV，依設定檔的欄位對應取值；問題資料記錄下來，不默默跳過"""
    series, issues, seen = {}, [], set()
    with open(path, newline="", encoding="utf-8") as f:
        for line_no, row in enumerate(csv.DictReader(f), start=2):   # 第 1 行是標題
            key = (row[cols["tool"]], row[cols["parameter"]])
            point_id = key + (row[cols["lot"]], row[cols["wafer"]])
            raw = (row[cols["value"]] or "").strip()
            if point_id in seen:
                issues.append({"type": "duplicate", "line": line_no, "raw": raw})
                continue
            seen.add(point_id)
            if raw == "":
                issues.append({"type": "missing", "line": line_no, "raw": raw})
                continue
            try:
                value = float(raw)
            except ValueError:
                issues.append({"type": "non_numeric", "line": line_no, "raw": raw})
                continue
            series.setdefault(key, []).append({
                "line": line_no, "time": row[cols["timestamp"]], "lot": row[cols["lot"]],
                "wafer": row[cols["wafer"]], "value": value})
    for key, points in series.items():
        times = [p["time"] for p in points]
        if times != sorted(times):
            issues.append({"type": "out_of_order", "line": None, "raw": f"{key[0]} {key[1]}"})
        points.sort(key=lambda p: p["time"])
    return series, issues


# ===== 2. 管制界限 =====
def control_limits(values):
    """I-MR 管制圖：中心線 = 平均值；σ = 移動全距平均 ÷ d2"""
    cl = sum(values) / len(values)
    mrs = [abs(b - a) for a, b in zip(values, values[1:])]
    sigma = (sum(mrs) / len(mrs)) / D2
    return {"cl": cl, "sigma": sigma, "ucl": cl + 3 * sigma, "lcl": cl - 3 * sigma}


# ===== 3. 規則判定 =====
def check_rules(values, cl, sigma, cfg):
    """逐點判斷 4 條規則；回傳 {規則: [觸發的索引]}"""
    z = [(v - cl) / sigma for v in values]          # 每點距離中心線幾個 σ
    hits = {r: [] for r in cfg if cfg[r]["enabled"]}
    for i in range(len(z)):
        if "R1" in hits and abs(z[i]) > cfg["R1"]["sigma"]:
            hits["R1"].append(i)
        n = cfg["R2"]["run_length"]
        if "R2" in hits and i >= n - 1:
            w = z[i - n + 1:i + 1]
            if all(x > 0 for x in w) or all(x < 0 for x in w):
                hits["R2"].append(i)
        n = cfg["R3"]["trend_length"]
        if "R3" in hits and i >= n - 1:
            w = values[i - n + 1:i + 1]
            diffs = [b - a for a, b in zip(w, w[1:])]
            if all(d > 0 for d in diffs) or all(d < 0 for d in diffs):
                hits["R3"].append(i)
        c = cfg["R4"]
        if "R4" in hits and i >= c["window"] - 1:
            w = z[i - c["window"] + 1:i + 1]
            if (sum(x > c["sigma"] for x in w) >= c["count"] or
                    sum(x < -c["sigma"] for x in w) >= c["count"]):
                hits["R4"].append(i)
    return hits


# ===== 4. 管制圖 =====
def draw_chart(path, title, values, lim, flagged, baseline_n):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    x = list(range(1, len(values) + 1))
    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(x, values, marker="o", markersize=3, linewidth=1, color="#4a6fa5")
    for y, style, label in [(lim["ucl"], "--", "UCL"), (lim["cl"], "-", "CL"), (lim["lcl"], "--", "LCL")]:
        ax.axhline(y, linestyle=style, color="#c0392b" if label != "CL" else "#2c3e50", linewidth=1)
        ax.text(len(values) + 1, y, f" {label} {y:.2f}", va="center", fontsize=8)
    for k in (1, 2):
        for s in (1, -1):
            ax.axhline(lim["cl"] + s * k * lim["sigma"], linestyle=":", color="#bbbbbb", linewidth=0.8)
    if flagged:
        ax.scatter([i + 1 for i in flagged], [values[i] for i in flagged], color="#e74c3c", zorder=3, s=25,
                   label="rule violation")
        ax.legend(loc="upper left", fontsize=8)
    if baseline_n:
        ax.axvspan(0.5, baseline_n + 0.5, color="#ecf0f1", zorder=0)
        ax.text(baseline_n / 2, ax.get_ylim()[1], "baseline", ha="center", va="top", fontsize=8, color="#7f8c8d")
    ax.set_title(title)
    ax.set_xlabel("wafer sequence")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


# ===== 5. 主流程 =====
def analyze(data_path, config, ocap, outdir, charts=True):
    cols, rules = config["columns"], config["rules"]
    series, issues = load_data(data_path, cols)
    outdir = Path(outdir)
    (outdir / "charts").mkdir(parents=True, exist_ok=True)
    results = []
    for (tool, param), points in sorted(series.items()):
        values = [p["value"] for p in points]
        fixed = config.get("fixed_limits", {}).get(f"{tool}/{param}")
        if fixed:
            lim = {"cl": fixed["cl"], "sigma": fixed["sigma"],
                   "ucl": fixed["cl"] + 3 * fixed["sigma"], "lcl": fixed["cl"] - 3 * fixed["sigma"]}
            start, source = 0, "使用既有管制界限"
        else:
            start = config["baseline_count"]
            lim = control_limits(values[:start])
            source = f"以基準期前 {start} 片計算"
        hits = check_rules(values[start:], lim["cl"], lim["sigma"], rules)
        hits = {r: [i + start for i in idx] for r, idx in hits.items()}
        events = [{"rule": r, "index": idx[0], "count": len(idx), "hits": idx, **points[idx[0]]}
                  for r, idx in hits.items() if idx]
        flagged = sorted({i for idx in hits.values() for i in idx})
        chart = f"charts/{tool}_{param}.png"
        if charts:
            draw_chart(outdir / chart, f"{tool} / {param}", values, lim, flagged, start)
        results.append({"tool": tool, "parameter": param, "limits": lim, "source": source,
                        "n": len(values), "events": sorted(events, key=lambda e: e["index"]),
                        "chart": chart, "points": points})
    write_outputs(results, issues, ocap, outdir)
    return results, issues


def write_outputs(results, issues, ocap, outdir):
    table = {o["rule"]: o for o in ocap}
    ooc = [r for r in results if r["events"]]
    out = ["# 設備 SPC 監控報告", "", *DISCLAIMER, "",
           f"- 監控項目：{len(results)} 組（設備 × 參數）",
           f"- 判定：{len(ooc)} 組 OOC（Out of Control，失控），{len(results) - len(ooc)} 組正常", "",
           "## 總覽", "", "| 設備 | 參數 | 判定 | 觸發規則 | CL | UCL | LCL |", "|---|---|---|---|---|---|---|"]
    for r in results:
        rules = "、".join(sorted({e["rule"] for e in r["events"]})) or "—"
        lim = r["limits"]
        out.append(f"| {r['tool']} | {r['parameter']} | {'OOC' if r['events'] else '正常'} | {rules} | "
                   f"{lim['cl']:.3f} | {lim['ucl']:.3f} | {lim['lcl']:.3f} |")
    for r in ooc:
        out += ["", f"## {r['tool']} ／ {r['parameter']}", "",
                f"- 管制界限：CL {r['limits']['cl']:.3f} ／ UCL {r['limits']['ucl']:.3f} ／ "
                f"LCL {r['limits']['lcl']:.3f}（{r['source']}）", "",
                "| 規則 | 首次觸發 | 批號 / 晶圓 | 數值 | 資料列 | 觸發點數 |", "|---|---|---|---|---|---|"]
        for e in r["events"]:
            out.append(f"| {e['rule']} {table[e['rule']]['title']} | 第 {e['index'] + 1} 片 | "
                       f"{e['lot']} / {e['wafer']} | {e['value']} | L{e['line']} | {e['count']} |")
        out += ["", "**OCAP 建議處置**", ""]
        for rule in sorted({e["rule"] for e in r["events"]}):
            o = table[rule]
            out.append(f"- **{rule} → {o['id']}**（{o['meaning']}）")
            out += [f"  {i}. {a}" for i, a in enumerate(o["actions"], start=1)]
        out += ["", f"![{r['tool']} {r['parameter']}]({r['chart']})"]
    counts = {t: sum(i["type"] == t for i in issues) for t in ["missing", "non_numeric", "duplicate", "out_of_order"]}
    out += ["", "## 資料品質檢查", "", "| 項目 | 筆數 | 資料列 |", "|---|---|---|"]
    names = {"missing": "缺值", "non_numeric": "非數字", "duplicate": "重複資料", "out_of_order": "時間順序錯亂"}
    for t, name in names.items():
        lines = ", ".join(f"L{i['line']}" for i in issues if i["type"] == t and i["line"]) or "—"
        out.append(f"| {name} | {counts[t]} | {lines} |")
    out.append("")
    out.append("問題資料不納入計算，並列於上表供人工確認。")
    (outdir / "spc_report.md").write_text("\n".join(out) + "\n", encoding="utf-8")

    with open(outdir / "violations.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["tool_id", "parameter", "rule", "ocap_id", "wafer_seq", "lot_id", "wafer_id",
                    "timestamp", "value", "cl", "ucl", "lcl", "source_line"])
        for r in results:
            lim = r["limits"]
            for e in r["events"]:
                for i in e["hits"]:
                    p = r["points"][i]
                    w.writerow([r["tool"], r["parameter"], e["rule"], table[e["rule"]]["id"], i + 1,
                                p["lot"], p["wafer"], p["time"], p["value"], round(lim["cl"], 3),
                                round(lim["ucl"], 3), round(lim["lcl"], 3), p["line"]])


def main():
    parser = argparse.ArgumentParser(description="設備資料 SPC 監控")
    parser.add_argument("data", help="設備資料 CSV")
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--ocap", default="ocap.json")
    parser.add_argument("--outdir", default="reports")
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    ocap = json.loads(Path(args.ocap).read_text(encoding="utf-8"))
    results, issues = analyze(args.data, config, ocap, args.outdir)
    ooc = sum(bool(r["events"]) for r in results)
    print(f"分析完成：{len(results)} 組資料，{ooc} 組 OOC，{len(issues)} 筆問題資料")
    print(f"報告：{Path(args.outdir) / 'spc_report.md'}")


if __name__ == "__main__":
    main()