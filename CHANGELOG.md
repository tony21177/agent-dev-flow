# 變更紀錄

## 0.1.7(2027-01-01)

- **測試沒過先找原因**:流程多一節「測試沒過的時候」,要先讀沒過的那一行判斷式、找到原因才改,並寫進 `.adf/triage/`。`adf run` 沒過時會多印一行提醒與該寫的路徑。為什麼:實際專案的 65 筆紀錄裡,37 筆是測試本身寫錯,只有 6 筆是程式壞了,沒找原因就改很容易改錯地方。沒寫不會被擋。
- **驗收員抽查原因紀錄**,驗收表多一節「沒過的原因抽查」。
- **合併別的分支之後要重跑測試**,才能說準備好。
- **部署後要實際打開看過**,連頁面引用的程式檔與樣式檔都要拿得到,才能說上線了。
- **不印整行指令**:列執行中的程式、排程、系統紀錄時,別的專案的金鑰可能寫在參數裡。
- 設定檔不用改。更新方式:`claude plugin marketplace update agent-dev-flow`,再 `claude plugin update agent-dev-flow@agent-dev-flow --scope project`,然後重開對話。想讓 CLAUDE.md 裡的規則區塊也跟上,再跑一次 `adf setup --refresh`。

## 0.1.6(2026-12-29)

- 修正「不能改某些檔」的判斷(H2、H3、H11 共用):`cp`、`mv`、`install`、`ln` 把東西放**進**一個目錄時,以前把整個目錄當成被改的對象。現在算的是目錄裡跟來源同名的那個檔。
- 補上一個漏洞:先在別處寫好再複製進去(例 `cp /tmp/x/settings.json .claude/`、`cp -t .claude …`、`cp -r /tmp/x/.claude .`)以前不會被擋,子 agent 可以這樣換掉 `.claude/settings.json`,任何 agent 可以這樣換掉外掛的設定檔與開關檔。現在一樣會擋。
- 少一種誤擋:在專案根目錄 `mv 某檔 .` 以前會被 H11 擋(把根目錄當成整個被搬走),現在放行。
- 設定檔不用改。更新方式:`claude plugin marketplace update agent-dev-flow`,再 `claude plugin update agent-dev-flow@agent-dev-flow --scope project`,然後重開對話。

## 0.1.5(2026-12-29)

- 修正 H12 收工檢查:同一個錯連續失敗被放行過之後,就算改回通過的內容、再改壞成一模一樣,也只會警告、不會再擋。現在改回通過的內容就會忘掉之前的放行紀錄。只影響有開 H12 的專案。
- 設定檔不用改。更新方式:`claude plugin marketplace update agent-dev-flow`,再 `claude plugin update agent-dev-flow@agent-dev-flow --scope project`,然後重開對話。

## 0.1.4(2026-12-28)

- 新增 H12 收工檢查(選用,**預設關**):程式改了、檢查沒過,主對話不准收工。之前只有交付時的 `adf gate` 會重跑測試,在那之前改壞了照樣可以說做完。
- 要開:由人在設定檔加 `"stop_check": {"run": ["test", "typecheck"]}`,寫的是 `commands` 裡的指令名。沒加的專案行為不變,`adf doctor` 會多列一行 H12。
- 內容沒變就不跑;連續擋 3 次後第 4 次放行並警告,放行不算通過;子 agent 還在做時先不查。細節在 README 第 8 節「收工檢查」。
- 更新方式:`claude plugin marketplace update agent-dev-flow`,再 `claude plugin update agent-dev-flow@agent-dev-flow --scope project`,然後重開對話。

## 0.1.3(2026-12-28)

- H5:主對話跑 `adf deploy` 時,Claude Code 會跳出來要人本人按同意。之前「部署要當次同意」只寫在說明裡,gate 過了 agent 就能自己部署。就算權限規則有 `Bash(adf:*)`、或用跳過權限詢問的模式,照樣會問。
- 行為有變:用 `claude -p` 這種沒有人可以按的方式跑 `adf deploy`,現在等於不執行;人在終端機直接下不受影響。不要這一步的話,把設定檔 `hooks` 的 `H5` 設成 `false`(部署只走 `adf deploy` 那條也會一起關)。
- 設定檔不用改。更新方式:`claude plugin marketplace update agent-dev-flow`,再 `claude plugin update agent-dev-flow@agent-dev-flow --scope project`,然後重開對話。

## 0.1.2(2026-12-27)

- H10(回覆用設定的語言)不再把 Claude Code 自己印的英文錯誤算成主對話的回覆。之前遇到登入過期或額度用完,那句英文會留在同一輪的紀錄裡,之後每次回報都被要求重寫一次,直到使用者再說話為止。主對話自己寫的英文照擋。
- 設定檔不用改。更新方式跟 0.1.1 一樣:`claude plugin marketplace update agent-dev-flow`,再 `claude plugin update agent-dev-flow@agent-dev-flow --scope project`,然後重開對話。

## 只改說明(2026-12-25)

- README 開頭加「為什麼要用」:跟直接下 prompt 開發差在哪、解決哪些問題、代價、什麼時候不值得用。程式沒有變,版號不變(0.1.1)。

## 0.1.1(2026-12-25)安全修正,已安裝的人請更新

**裝了 0.1.0 的人要更新**,兩道指令照順序跑,然後重開對話:`claude plugin marketplace update agent-dev-flow`,再 `claude plugin update agent-dev-flow@agent-dev-flow --scope project`。**少跑第一道會顯示「already at the latest version (0.1.0)」,其實沒有更新**(實測);從本機資料夾加進來的,把那個資料夾更新到這一版(例如 `git pull`)。設定檔不用改。

修掉的洞(公開後由使用者回報):

- **`adf run` 是 hook 的後門。** 同一道指令直接下會被 H1、H2、H3、H4、H5、H11 擋,包成 `adf run --cmd "<指令>"` 就全部放行:主對話改產品程式、子 agent `git push` 與讀金鑰類的檔、唯讀角色改檔、子 agent 跑 `adf confirm`、任何 agent 跑 `adf override` 或建立開關檔。建議的允許規則有 `Bash(adf:*)`,所以不會跳出詢問。
- **`adf run deploy` 直接部署**,不看 gate 通過紀錄,子 agent 也能跑。
- 同一類:`sh -c`、`bash -c`、`eval`、雙引號裡的 `$(…)` 與反引號、餵給 `sh` 的 heredoc、同一行設的變數拿來當指令、`find -exec`、`xargs -n 1 …`、`npm run <script>`、`make <目標>`、第二意見的外部指令,裡面的指令都沒有檢查。
- `rm -rf .claude`、`mv .claude …` 可以把設定檔與開關檔所在的目錄整個弄走(H11 之前只比對檔案本身)。
- 指令名稱加引號(`"git" push`、`'adf' override x`)整道指令不檢查;`python3 -u <路徑>/adf …` 認不出是 `adf`;子 agent 用重導向讀金鑰類的檔(`cat < .env`)不擋。

- 子 agent 可以把金鑰類的檔搬走再讀:`cp .env /tmp/z`、`mv`、`tar`、`git show HEAD:.env` 都不擋(之前只認 `cat`、`grep` 等十幾個會讀檔的指令);`Grep`、`Glob` 工具指名該檔也不擋。

現在的做法:

- hook 把包在裡面真正要跑的指令拿出來,用同一個人的身分走同一套檢查;`adf run <名稱>` 展開成設定檔的指令加上額外參數再查;包好幾層也一樣。看不出裡面要跑什麼(指令名稱是變數或另一道指令的輸出、包超過 8 層)就擋。
- `adf run` 自己拒絕(不經 hook、人在終端機直接下也一樣):名稱是 `deploy` 或內容就是設定檔的部署指令 → 要用 `adf deploy`;裡面再呼叫 `adf confirm`、`adf override`、`adf setup --merge` / `--remove`、`adf deploy`、或再包一層 `adf run` → 不執行。`adf gate` 的必跑指令與第二意見的外部指令也套同一條。
- H4(主對話不改產品程式)補上 `cp`、`mv`、`rm`、`install`、`ln`、`truncate`、`dd`、`touch`、`perl -pi`、`sed -i` 的各種寫法、`find -delete`、`git checkout` / `git restore` 帶路徑、`git rm`、`git mv`;看不出會改哪些檔的 `git apply`、`git stash pop`、`git stash apply`、`patch` 在專案裡一律擋,訊息說派 implementer。H3、H11 用同一份「這道指令會寫到哪裡」的判斷。

- H2 不再維護「會讀檔的指令」清單:子 agent 的指令只要有一個字指到 `protected.no_read` 的檔(檔名本身、`@檔`、`x=檔`、`<版本>:檔`、`<` 的來源)就擋,不管是哪個指令。`Read`、`Grep`、`Glob` 指名該檔或用衝著它來的檔名樣式也擋。只用到檔名的 `echo`、`printf`、`ls`、`test` 不擋;設定檔的指令自己寫到的(例如 `--env-file=.env`)用 `adf run <名稱>` 跑不擋。

行為有變、可能要留意的地方:

- 子 agent 的 `cp .env.example .env`、`touch .env`、`git rm --cached .env` 現在會被 H2 擋(指令指到 `.env`)。這類事交給主對話或人做。

- 主對話用 `git checkout -- <產品程式的檔>`、`git restore`、`git apply`、`git stash pop` 還原或套用改動會被 H4 擋(之前不擋)。要做就派 implementer,或由人在終端機做。
- 唯讀角色的 `cp <專案裡的檔> <專案外>` 現在不擋了(之前把來源也當成被改的檔)。
- `adf run` 裡再呼叫 `adf run` 現在直接拒絕(之前會兩層互等同一把鎖,卡到逾時)。
- 設定檔的指令、`package.json` 的 script、`Makefile` 自己寫到的檔不算角色在改專案(例如測試指令先清掉輸出目錄),其餘規則照查。

還是看不到的:腳本檔的內容(`sh x.sh`、`python3 x.py`)、別的語言裡再呼叫的指令、環境變數的值;子 agent 沒指名卻掃到金鑰類的檔(`grep -r x .`)。寫在 README 第 12 節。

其他:

- 測試:每一條會看 Bash 指令的 hook 都有一組「直接下、用各種方式包起來」的表,新增 hook 沒補會失敗。
- README:Python 3.13 也跑過單元測試(別人回報)。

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
