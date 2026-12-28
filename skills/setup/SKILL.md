---
name: setup
description: 第一次在專案裡設定 agent-dev-flow(產生設定檔、CLAUDE.md 規則區塊、規格範本),或更新、移除設定。使用者打 /agent-dev-flow:setup、說「設定開發流程」「移除 agent-dev-flow」時用。
---

# 設定 agent-dev-flow

`adf` 是這個外掛附的指令,已經在你的 Bash 的 PATH 裡(使用者自己的終端機沒有;要他執行時給 `adf doctor` 最下面那種含完整路徑的寫法)。全程用使用者講的語言。

`adf` 被權限拒絕時:請使用者先照 README 第 4 節把允許規則加進專案的 `.claude/settings.json`(`adf setup --rules` 會印同一份),並確認這個資料夾在 Claude Code 裡按過「信任」。

參數是 `remove` → 跳到「移除」。參數是 `refresh` 或專案已經有 `.claude/agent-dev-flow.json` → 跳到「已經設定過」。

## 第一次設定

1. 跑 `adf setup --detect`。它印一份 JSON:語言、產品目錄、測試 / 型別 / e2e / 啟動伺服器的指令、有沒有畫面、金鑰類檔名、是不是 git repo,以及 `ask`(偵測不到、一定要問使用者的事;每一項都要在第 2 題裡問到,不要自己猜)。
   - `is_git_repo` 或 `has_commit` 是 false:告訴使用者「驗收與把關要靠 commit,請先 git init 並做第一個 commit」,**停在這裡**,不產生任何檔。
2. 問使用者下面 5 題(一次問完,偵測到的值當預設;不要多問):
   1. **誰能拍板**(確認規格、裁決爭議;寫稱呼,可以多人)?正式部署是不是只有其中某些人能同意?
   2. **偵測結果對不對**:用一張表列出 語言、產品目錄、測試指令、型別檢查指令、e2e 指令、有沒有畫面、啟動本機伺服器的指令(`serve`,有伺服器才要)、瀏覽器自動化工具的指令(`browser`,有畫面才要;例 `npx playwright`,問使用者這台用哪個、裝在哪)、各角色的模型(預設 implementer opus、acceptance opus、researcher fable、examiner 與 reviewer 跟主對話相同)。`found` 裡標「沒偵測到」的照實寫「沒偵測到」。錯的才改。
      - 有伺服器或畫面、卻沒有 e2e 指令時,要講清楚:一般與重級交付時驗收表至少要有一條「實跑」(驗收員自己把它跑起來走一次)。建議現在補一支最小的實跑指令填進 `e2e`(起服務或開畫面 → 做一件使用者會做的事 → 結果不對就 exit 1;README 第 4 節有範例);不補也能走,但驗收員每次要自己寫腳本,寫不出來就會卡在驗收那一關。問使用者要現在補、之後補、還是這個專案在本機跑不起來(那就每一版由能拍板的人記「例外:實跑 …」)。
   3. **部署指令**是什麼(可以回答「沒有」或「手動」)?
   4. **碰不得的東西與重的目錄**:列出偵測到的金鑰類檔名當建議;問有沒有測試時不能動的資料(正式環境、真實帳號);哪些目錄是收錢、個人資料、或多人同時操作的;哪些目錄是畫面。
   5. **要不要自動挑長期筆記**。問之前先講明這三件事:
      - 每次對話被壓縮或結束時,會另外呼叫一次模型(算進用量)。
      - 送出去的只有人與主對話的對話文字(不含工具輸出與檔案內容,金鑰樣式先遮掉),外加已有筆記的標題(用來避免重複挑),送到跟主對話同一家的模型。
      - 挑出來的只是候選,要經過 `/agent-dev-flow:save-notes` 整理才會變成筆記。
      - 怎麼關:由人把設定檔的 `notes.enabled` 改成 `false`(隨時可以改,下一次觸發就生效)。
      然後問:「預設是開。要關嗎?(沒回答就是開)」。這三件事與怎麼關一定要先講完,才能把答案寫進設定檔。
3. 用 Write 工具把答案寫成專案裡的 `.adf/setup-answers.json`(`.adf/` 不進版控;套用成功後這個檔會自動刪掉)。只寫使用者回答的或要覆蓋偵測結果的欄位:
   ```json
   {
     "approvers": ["負責人"],
     "deploy_approvers": ["負責人"],
     "language": "zh-TW",
     "product_paths": ["src"],
     "ui_paths": ["src/ui"],
     "heavy_paths": ["src/payment"],
     "commands": {"test": "npm test", "serve": "npm start", "browser": "npx playwright", "deploy": "沒有"},
     "has_ui": true,
     "ui": {"base_url": "http://localhost:3000", "users": "第一次用、用手機的一般人", "viewports": [390, 320]},
     "protected": {"data": "測試只能用自己建的資料,不碰正式環境"},
     "models": {"implementer": "opus", "acceptance": "opus", "researcher": "fable", "examiner": "inherit", "reviewer": "inherit"},
     "notes": {"enabled": true}
   }
   ```
   使用者第 5 題回答要關就寫 `"notes": {"enabled": false}`;回答開或沒回答就寫 `"notes": {"enabled": true}`(沒回答也是開)。使用者沒指定模型就不要寫 `models`:設定指令會寫入預設(implementer opus、acceptance opus、researcher fable、examiner 與 reviewer 是 `inherit`,也就是跟主對話相同)。不要把金鑰寫進去。
4. 跑 `adf setup --apply .adf/setup-answers.json`。它會建立設定檔、`CLAUDE.md` 的規則區塊(只動標記之間那一段)、規格範本、`docs/flow-feedback.md`、長期筆記索引、`.gitignore` 的 `.adf/`。把它印的內容原樣轉給使用者,包含「長期筆記:開(關閉方法…)」那一行與「建議的允許規則」那一段(那是請人自己決定要不要加進專案設定,你不要去改任何 settings 檔)。
5. 跑 `adf doctor`,把「沒在擋的檢查」與「沒有保護的層」講給使用者聽。測試跑得快(兩分鐘內)的專案,順帶講一句:可以開收工檢查 H12(檢查沒過就不准收工),由他自己在設定檔加 `"stop_check": {"run": ["test"]}`;不要替他決定。
6. 請使用者 commit 這些檔(或他同意後你用 `git add <路徑>` 列出路徑 commit),然後**重開對話**(新的對話才會照設定跑)。commit 會在目前的分支上;不要自己開分支,使用者想分開就請他先自己開。安裝外掛時 Claude Code 建的 `.claude/settings.json`(啟用外掛的那一行)也建議一起 commit,這樣別人拉下專案就有同一套流程。

## 已經設定過

- 只更新規則區塊、範本、`.gitignore`:`adf setup --refresh`。
- 外掛更新後補新欄位:跑 `adf setup --merge --dry-run` 把會補的內容給使用者看;他同意後,**請他自己**在 Claude Code 以外的終端機執行 `adf doctor` 最下面那種完整路徑的指令(把 `override …` 換成 `setup --merge`)。設定檔只能由人改,你不要自己寫。
- 要改某個欄位的值:告訴使用者改哪個欄位,請他自己編輯 `.claude/agent-dev-flow.json`。

## 移除

1. 跑 `adf setup --remove --dry-run`,把會刪與不會刪的清單給使用者看。
2. 他同意後,請他自己在 Claude Code 以外的終端機執行同一個指令去掉 `--dry-run`(用 `adf doctor` 印的完整路徑寫法)。你不要自己執行。
3. 之後解除安裝:`claude plugin uninstall agent-dev-flow@agent-dev-flow --scope project`(裝在專案範圍時要帶 `--scope project`,不帶會失敗)。只想暫時停用:請人建立開關檔 `.claude/agent-dev-flow.off`。
