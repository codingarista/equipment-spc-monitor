# 設備資料 SPC 監控工具（equipment-spc-monitor）

[中文](README.md) ｜ [日本語](README.ja.md)

自動讀取設備感測資料，以 SPC（統計製程管制）規則判斷製程是否失控，並對應 OCAP 處置建議，產生報告與管制圖。

## 專案緣起

本專案延續 [test-log-analyzer](https://github.com/codingarista/test-log-analyzer)（測試 log 異常分析工具）的設計方法，套用到製造現場的設備監控，為新開發的專案。目的是驗證「把現場經驗轉成可重複、可驗證的自動判斷」這套做法，能否應用到不同場景。

**為什麼不直接更新原專案？**

1. 兩者的資料型態與判斷方法不同，合併在同一個專案中，會讓兩套獨立的邏輯混在一起，不易維護與理解
2. 分開維護，能讓每個專案的目的清楚，閱讀時一眼就知道各自解決什麼問題

**與原專案的差異**

以下比較兩個專案，說明延續了什麼、改變了什麼。

| | test-log-analyzer | 本專案 |
|---|---|---|
| 場景 | 顯示器壓力測試 | 製造現場設備監控 |
| 資料 | 一筆一筆的事件 log（發生了什麼） | 連續的量測值（溫度、壓力是多少） |
| 判斷方式 | 事件規則（出現某錯誤就算異常） | 統計方法（從資料算出管制界限，再看趨勢） |
| 處置對應 | 已知問題資料庫 | OCAP（失控處置計畫） |

- **延續的做法**：規則判斷、處置經驗文件化、門檻放在設定檔、以模擬資料與解答自動驗證
- **新增的想法**：以統計方法建立管制界限、以趨勢規則提早發現漂移、資料品質檢查、輸出可供儀表板使用的資料

## 遇到的問題

製造現場的設備持續產生大量感測資料（溫度、壓力等）。若只在數值超出界限時才處理，緩慢的漂移或偏移往往發現得太晚；而異常發生時該如何處置，也容易依賴個人經驗。

## 察覺到的潛在問題

- 只看「是否超出界限」，緩慢漂移要很久才會被發現
- 設備與參數一多，人工逐一檢視管制圖跟不上
- 異常處置方式因人而異，結果不一致
- 真實資料常有缺值、格式錯誤，若默默跳過會影響判斷的可信度
- 不同設備、參數適用的管制界限與規則不同，需要能調整

## 解決方式

| 問題 | 解決方式 | 對應檔案 |
|---|---|---|
| 漂移發現太晚 | 除了超出界限，另以趨勢規則（R2～R4）提早警告 | `spc_monitor.py` |
| 人工檢視跟不上 | 自動判斷所有設備與參數，產生報告與管制圖 | `spc_monitor.py` |
| 處置方式不一致 | 每條規則對應 OCAP 處置步驟 | `ocap.json` |
| 髒資料影響判斷 | 缺值、非數字、重複、時間錯亂另列於報告，不默默跳過 | `spc_monitor.py` |
| 界限與規則需可調整 | 欄位對應、規則、管制界限皆放在設定檔 | `config.json` |

詳細定義與判斷標準：[`docs/spc_definitions.md`](docs/spc_definitions.md)

## 成果

| 設備／參數 | 放入的情境 | 判斷結果 |
|---|---|---|
| EQP-A 溫度、壓力／EQP-B 壓力 | 正常 | 正常，無誤判 |
| EQP-C 溫度 | 第 121 片突發偏高 | R1 於第 121 片觸發 |
| EQP-B 溫度 | 第 141 片起逐漸上升 | R4 於第 150 片警告，**比 R1（第 156 片）早 6 片** |
| EQP-C 壓力 | 第 151 片起整體上移 | R4 於第 164 片警告，**比 R1（第 190 片）早 26 片** |

![EQP-B 溫度管制圖](reports/charts/EQP-B_chamber_temp.png)

完整報告：[`reports/spc_report.md`](reports/spc_report.md)

## 系統架構

```mermaid
flowchart LR
    G["generator.py<br/>模擬資料產生器"] --> D[("equipment_data.csv<br/>設備感測資料")]
    D --> M["spc_monitor.py<br/>SPC 監控工具"]
    C[("config.json<br/>欄位對應・規則・界限")] --> M
    O[("ocap.json<br/>OCAP 處置")] --> M
    M --> R[("spc_report.md<br/>報告＋管制圖")]
    M --> V[("violations.csv<br/>違規清單")]
    V -.-> P["Power BI 等<br/>儀表板工具"]
```

## 使用情境

```mermaid
flowchart TD
    subgraph S1["設備"]
        A1["每片晶圓記錄溫度、壓力等數值"]
    end
    subgraph S2["監控工具"]
        B1["資料品質檢查"] --> B2["SPC 規則判定"]
        B2 --> B3{"觸發規則？"}
        B3 -- 是 --> B4["對應 OCAP，產生報告與管制圖"]
        B3 -- 否 --> B5["判定正常"]
    end
    subgraph S3["工程師"]
        C1["依 OCAP 步驟處置"]
        C2["確認原因，更新 OCAP 內容"]
    end
    A1 --> B1
    B4 --> C1 --> C2
    C2 -.->|累積處置經驗| B4
```

## 分析流程

```mermaid
flowchart TD
    A([開始]) --> B[/"讀取資料與設定檔"/]
    B --> C["資料品質檢查<br/>問題資料另列"]
    C --> D["依設備 × 參數分組"]
    D --> E{"有既有管制界限？"}
    E -- 是 --> F["使用既有界限"]
    E -- 否 --> G["以基準期計算界限"]
    F --> H["逐點判定 R1～R4"]
    G --> H
    H --> I["對應 OCAP"]
    I --> J[/"輸出報告、管制圖、violations.csv"/]
    J --> K([結束])
```

## 使用方式

執行需求：Python 3.8 以上。

```bash
# 1. 安裝套件（matplotlib、pytest）
python -m pip install -r requirements.txt

# 2. 產生模擬資料
python sample_data/generator.py

# 3. 執行 SPC 監控，報告輸出到 reports 資料夾
python spc_monitor.py sample_data/equipment_data.csv

# 4. 執行自動測試
python -m pytest
```

| 輸出 | 說明 |
|---|---|
| `reports/spc_report.md` | 總覽、規則觸發、OCAP 建議、資料品質檢查 |
| `reports/charts/*.png` | 各設備與參數的管制圖 |
| `reports/violations.csv` | 所有觸發點的清單，可直接匯入 Power BI 等工具 |

## 驗證方式

| 層次 | 做法 | 證明什麼 |
|---|---|---|
| 1. 情境資料 | 刻意放入漂移、偏移、突發異常與髒資料 | 異常全部找到、正常設備無誤判 |
| 2. 手算範例 | 以 5 筆資料手算管制界限與各規則 | 計算與判定邏輯正確 |
| 3. 大量隨機資料 | 30 萬筆常態分布資料 | 各規則誤報率與統計理論值相符 |
| 4. 邊界情況 | 剛好等於界限、只有 1 筆資料、欄位名稱不同 | 極端情況下不會誤判或當掉 |

## 設計決策

- **使用 I-MR 管制圖**：每片晶圓一筆量測值，以移動全距估算 σ，較不受基準期內的漂移影響
- **規則判斷，不交給 AI**：確保相同資料每次得到相同結果，且每個判斷都能追溯到資料列
- **欄位對應放在設定檔**：套用不同格式的真實資料時，只需修改設定，不需修改程式
- **髒資料不默默跳過**：列於報告供人工確認，維持判斷的可信度
- **輸出 CSV 供儀表板使用**：Python 負責自動判斷與產生報告，管理層儀表板可再交由 Power BI 等工具呈現

## 目前的限制與未來改善

- 以模擬資料驗證；套用真實資料前，需與製程／設備工程師確認管制界限、啟用規則與 OCAP 內容
- 判定以資料大致呈常態分布、彼此獨立為前提
- 目前為批次執行；未來可加入排程或即時資料串接

## 開發方式

本專案使用 AI 工具（Claude）協助開發。

- 問題定義、判斷規則與設計決策為自行規劃
- 程式碼由 AI 協助產生，經執行並確認輸出結果後納入，並以 pytest 驗證結果
- 異常判斷全部由程式規則執行，確保結果一致、可追溯

## English Summary

An SPC (Statistical Process Control) monitoring tool for equipment sensor data. It checks data quality, builds I-MR control limits, applies four Western Electric/Nelson-style rules, maps each violation to an OCAP (Out of Control Action Plan), and generates a report, control charts, and a Power BI-ready CSV. Correctness is verified at four levels, including a 300,000-point test confirming false-alarm rates match statistical theory. All data is synthetic.

## Author

**Arista Wu**（[@codingarista](https://github.com/codingarista)）

B.S. in Computer Science｜Interests: Japanese, AI