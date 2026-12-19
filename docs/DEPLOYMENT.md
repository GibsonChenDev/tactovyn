# 部署、更新、備份與排錯

Tactovyn 有兩個部分，來自同一份程式碼：

| 部分 | 給誰用 | 在哪裡執行 | 資料存在哪裡 |
| --- | --- | --- | --- |
| 桌面版（Windows） | 做回測的人 | 自己的電腦 | `%LOCALAPPDATA%\Tactovyn\` |
| 雲端報表後台 | 檢視報表的人 | Render（免費方案） | Neon PostgreSQL（免費方案） |

回測、行情與策略運算都只在桌面版。雲端後台沒有行情資料，也不重新計算，只保存與顯示桌面版上傳的報表。

免費方案的額度與限制會變動，請以 [Render](https://render.com/docs/faq) 與 [Neon](https://neon.com/docs/introduction/plans) 的官方說明為準。目前已知的影響：Render 免費服務閒置後會休眠，下一次開啟或上傳需要等大約一分鐘。

## 1. 桌面版

### 取得程式

1. 把專案推到 GitHub。
2. 打版本標籤並推送：`git tag v0.1.0 && git push origin v0.1.0`（或在 GitHub 的 Actions 頁面手動執行 `windows-build`）。
3. 等建置完成，在該次執行的 Artifacts，或 Releases 頁面，下載 `Tactovyn-windows-x64.zip`。
4. 解壓縮到任意資料夾，執行 `Tactovyn.exe`。

建置流程會讓打包好的程式先自我檢查（啟動、載入頁面、匯入測試資料、跑一段自動回測並讀取報表），沒通過就不會產生下載檔。

**尚未在真實的 Windows 電腦上驗收。** 打包設定與自我檢查已在 Linux 上實際執行通過，但 Windows 上的視窗、WebView2 與 SmartScreen 行為要等第一次在 GitHub 建置並下載執行後才能確認。

### 第一次執行

- 程式沒有程式碼簽章，Windows SmartScreen 會警告。點「其他資訊」再點「仍要執行」。要消除警告需購買程式碼簽章憑證。
- 行情資料不包含在程式內。建立回測時會自動下載需要的月份，也可以在「設定」頁預先下載（來源是 Exness 官方的歷史報價檔，只供自己研究使用）。

### 更新

下載新版 zip，解壓縮後取代舊的程式資料夾。回測紀錄與行情資料在 `%LOCALAPPDATA%\Tactovyn\`，不會被動到；資料庫結構會在啟動時自動升級。

### 備份與還原

- 備份：關閉程式，複製整個 `%LOCALAPPDATA%\Tactovyn\`。
- 只備份回測紀錄：複製其中的 `tactovyn.db`（程式關閉時）。行情資料（`market\`）可以重新下載。
- 還原：關閉程式，把備份放回同一個位置再啟動。

### 排錯

| 狀況 | 處理 |
| --- | --- |
| 出現「無法啟動」 | 看 `%LOCALAPPDATA%\Tactovyn\logs\tactovyn.log` 最後幾行 |
| 沒有出現程式視窗，改開瀏覽器 | 電腦沒有 WebView2。功能相同；關掉小視窗就結束程式。可安裝 Microsoft Edge WebView2 Runtime |
| 下載行情失敗 | 確認能連到 `ticks.ex2archive.com`；當月尚未結束的月份不能下載。回測頁按「重新下載」只重抓失敗的月份 |
| 無法更新：行情正在下載 | 有月份在下載或排隊時不能重新啟動；等回測列表的下載進度跑完再更新 |
| 上傳顯示連不上後台 | 後台剛從休眠醒來時要等一分鐘左右，稍後再按一次 |
| 上傳顯示連結已失效 | 後台密碼改過或帳號被停用。到「設定」解除連結後重新連結 |

## 2. 雲端報表後台

### 建立資料庫（Neon）

1. 到 Neon 建立免費專案，區域選離使用者近的（例如 Singapore）。
2. 複製連線字串，格式類似 `postgresql://使用者:密碼@主機/資料庫?sslmode=require`。

### 建立服務（Render）

1. Render 選 New > Blueprint，選這個 GitHub 專案。Render 會讀取根目錄的 `render.yaml`，用 `Dockerfile` 建置。
2. 填入三個值：

| 變數 | 內容 |
| --- | --- |
| `TACTOVYN_DATABASE_URL` | Neon 的連線字串 |
| `TACTOVYN_ADMIN_USERNAME` | 第一個管理者帳號（3 到 40 個小寫英數字與 `. _ -`） |
| `TACTOVYN_ADMIN_PASSWORD` | 管理者的初始密碼，至少 10 個字元 |

3. 部署完成後開啟 Render 給的網址（`https://….onrender.com`），用管理者帳號登入，到「帳號」頁變更密碼。

第一次啟動會自動建立資料表與管理者帳號。之後重新啟動不會改動已存在的帳號，所以在畫面上改過的密碼不會被環境變數蓋回去。沒有設定資料庫時服務會拒絕啟動，不會把報表寫到會消失的暫存磁碟。

HTTPS 由 Render 提供。登入 Cookie 只在 HTTPS 下傳送（HttpOnly、SameSite=Strict）。

### 建立受邀帳號

後台不開放註冊。帳號用命令列建立，在任何裝了 [uv](https://docs.astral.sh/uv/) 的電腦上、對著同一個資料庫執行：

```bash
cd backend
export TACTOVYN_DATABASE_URL='postgresql://…（Neon 的連線字串）'

uv run tactovyn user add client01                 # 建立投資人帳號，印出一次性的隨機密碼
uv run tactovyn user add boss --role admin        # 建立管理者
uv run tactovyn user list
uv run tactovyn user password client01            # 重設密碼，並登出該帳號所有裝置
uv run tactovyn user disable client01             # 停用（enable 恢復）
```

| 角色 | 能看到的報表 |
| --- | --- |
| 投資人（investor） | 只有自己上傳的 |
| 管理者（admin） | 所有帳號上傳的，並顯示上傳者 |

把帳號與初始密碼交給對方後，請對方登入後到「帳號」頁自行變更密碼。

### 桌面版連結後台並上傳

1. 桌面版「設定」頁的「雲端後台」填入後台網址、帳號、密碼，按「連結」。桌面版只保存後台發的憑證，不保存密碼。
2. 到任一回測的報表頁按「上傳到後台」。人工回測可以在進行中上傳，之後回測有變動會提示可以重新上傳；同一個回測重新上傳會取代後台的舊版本。自動回測要完成後才能上傳。

### 更新

推送到 GitHub 的預設分支後 Render 會自動重新部署。資料庫結構在啟動時自動升級。

### 備份與還原

後台的報表都是桌面版的副本：桌面版的回測還在，就能重新上傳。帳號與已上傳的報表存在 Neon。

```bash
# 備份（需要 PostgreSQL 用戶端工具）
pg_dump "postgresql://…" --format=custom --no-owner --file tactovyn-cloud.dump

# 還原到一個新的空資料庫，再把 TACTOVYN_DATABASE_URL 指過去
pg_restore --no-owner --dbname "postgresql://…新的資料庫" tactovyn-cloud.dump
```

Neon 另有依時間點還原的功能，可保留的時間長度依方案而定。

### 排錯

| 狀況 | 處理 |
| --- | --- |
| 開啟網址要等很久 | 免費服務休眠後的第一次連線，約一分鐘 |
| 服務啟動失敗，記錄檔寫 `TACTOVYN_DATABASE_URL is not set` | 在 Render 的 Environment 補上 Neon 連線字串 |
| 記錄檔寫管理者帳號或密碼不能用 | 帳號格式或密碼長度不符（至少 10 個字元） |
| 登入顯示失敗次數過多 | 同一帳號連續錯 5 次會鎖 15 分鐘；管理者可用 `user password` 重設 |
| 忘記管理者密碼 | 用上面的命令列對資料庫執行 `user password <帳號>` |

### 在自己的電腦上試跑後台

```bash
docker build -t tactovyn-cloud .
docker run --rm -p 10000:10000 \
  -e TACTOVYN_DATABASE_URL='postgresql://…' \
  -e TACTOVYN_ADMIN_USERNAME=admin -e TACTOVYN_ADMIN_PASSWORD='至少十個字元' \
  -e TACTOVYN_COOKIE_SECURE=false \
  tactovyn-cloud
# http://localhost:10000 （TACTOVYN_COOKIE_SECURE=false 只用於沒有 HTTPS 的本機測試）
```

## 3. 策略的修改

策略演算法獨立在 `backend/app/domain/strategy/`，以「策略 id + 版本」註冊。調整規則時新增一個版本，不修改舊版本：舊回測保留當時的版本與結果，新回測選新版本，兩者可以在報表中各自呈現。回測引擎、撮合、報表與畫面都不需要改動。
