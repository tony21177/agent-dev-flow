# 變更紀錄

## 只改說明(2026-12-25)

- README 寫清楚:平常直接講需求就好,不用每次打 `/agent-dev-flow:flow`。程式沒有變,版號不變。

## 0.1.0(2026-12-25)

第一個公開的版本。早期版本:驗過與還沒驗過的範圍寫在 README 的「目前狀態」。

- 三個指令:`/agent-dev-flow:setup`(第一次設定、更新、移除)、`/agent-dev-flow:flow`(照流程做一個功能)、`/agent-dev-flow:save-notes`(整理長期筆記)。
- 五個角色:實作 `implementer`、出題 `examiner`、操作審查 `reviewer`、驗收 `acceptance`、調研 `researcher`。
- 三種輕重(輕、一般、重),由 `adf gate` 依設定檔的目錄覆核。
- 11 條 hook(H1–H11):金鑰類檔案與整包加檔、子 agent 的禁區、角色只能寫自己的報告、主對話不改產品程式、部署只走 `adf deploy` 等。
- `adf` 把關程式:
  - `adf run`:跑指令並留下綁 commit 的結果檔;`--expect-fail` 給「故意弄壞一次」用。
  - `adf confirm`、`adf stamp`:確認行與報告帶規格指紋,確認之後改了需求 gate 會知道。`adf confirm` 每次先印出跟上次確認相比改了哪些行(`--diff` 只看不記)。級別、「這版做」、「邊界決定」只要有改就要人重新確認,沒有「只是補充說明」的例外;規格其他節可以隨時補。
  - gate 通過訊息列出確認紀錄(每次確認之間改了幾行);重級的出題清單記著規格指紋,對不上時列「注意」。
  - `adf gate`:交付前逐關檢查,全過才印「可以交付」;`adf deploy` 只放行過了 gate 的 commit。
  - `adf doctor`、`adf setup`、`adf notes`、`adf override`。
- 設定檔 `.claude/agent-dev-flow.json`:不假設語言、框架、部署平台,指令都來自設定。
- 長期筆記:對話壓縮或結束時自動挑候選(可關),人工整理後才寫成筆記。

已知的限制見 README 第 12 節「這套流程抓不到什麼」:gate 擋的是粗心與忘記,不是防惡意。
