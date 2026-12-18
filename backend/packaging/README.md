# Windows 桌面版打包

桌面版和網頁版是同一份程式：`app/desktop.py` 在本機 `127.0.0.1` 的隨機連接埠啟動 API，
再開一個視窗顯示同一套介面。不對外開放任何連接埠。

## 取得安裝檔

1. 把專案推到 GitHub。
2. 打上版本標籤並推送，例如 `git tag v0.1.0 && git push origin v0.1.0`，
   或在 GitHub 的 Actions 頁面手動執行 `windows-build`。
3. 完成後在該次執行的 Artifacts（或 Releases）下載 `Tactovyn-windows-x64.zip`。
4. 解壓縮到任意資料夾，執行 `Tactovyn.exe`。

建置流程會先讓打包好的程式自我檢查一次（啟動、載入頁面、匯入產生的測試資料、
跑一段自動回測並讀取報表），沒通過就不會產生下載檔。

## 使用者資料位置

`%LOCALAPPDATA%\Tactovyn\`

| 內容 | 位置 |
| --- | --- |
| 回測紀錄資料庫 | `tactovyn.db` |
| 下載的行情資料 | `market\` |
| 記錄檔（回報問題時提供） | `logs\tactovyn.log` |

更新程式只需要換掉解壓縮的資料夾，上面的資料不會被動到。
備份時複製整個 `%LOCALAPPDATA%\Tactovyn\` 即可。

## 已知事項

- 程式沒有程式碼簽章，第一次執行時 Windows SmartScreen 會出現警告，
  需要點「其他資訊」再點「仍要執行」。要消除警告需購買程式碼簽章憑證。
- 視窗使用 Windows 內建的 WebView2（Windows 11 內建，Windows 10 多數已安裝）。
  沒有 WebView2 時會改用預設瀏覽器開啟，並顯示一個小視窗，關閉它就結束程式。
- 行情資料不包含在程式內，第一次使用請到「設定」頁下載。

## 本機建置（開發用）

```
cd frontend && npm ci && npm run build
cd ../backend && uv sync --group desktop
uv run pyinstaller packaging/tactovyn.spec --noconfirm
dist/Tactovyn/Tactovyn --smoke --seed --data-dir <暫存資料夾>
```
