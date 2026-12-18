# Decisions

C＝需求方已確認、P＝工程預設、O＝待實際確認。規格 01 的 D01–D12、UI-01、DATA-01 不重複列出。

| ID | 日期 | 決策 | 狀態 | 說明 |
|---|---|---|---|---|
| X01 | 2026-12-18 | 產品名稱 Tactovyn，取代暫名 Trading Research | C | 需求方提供品牌概念板。商標/網域查核 O |
| X02 | 2026-12-18 | 部署目標改為免費、push 即部署：Render Free Web Service（單一 Docker image 同時提供 SPA 與 API）＋ Neon Free PostgreSQL | C（需求方指定免費簡單）／P（具體平台） | 取代 02 §7 的 VPS 預設。Compose 保留為本機開發與升級路徑 |
| X03 | 2026-12-18 | 免費主機上自動回測在 API 行程內背景執行緒執行；Compose 用獨立 worker。同一份 runner 程式碼 | P | Render 免費方案無 background worker。中斷的 job 標 FAILED 可重試 |
| X04 | 2026-12-18 | 不採前後端分網域 | P | 跨站 cookie 會被瀏覽器阻擋；規格要求同網域 API |
| X05 | 2026-12-18 | accent 用品牌 Champagne Gold；warning/CHoCH 往橘色移；profit/loss 維持 05 的青綠/紅 | P，待需求方看 M0 原型核准 | 見 IMPLEMENTATION_PLAN R2 |
| X06 | 2026-12-18 | 無行情授權，M0 起使用固定 seed 的合成 tick，所有畫面與 manifest 標 SYNTHETIC | C（規格允許） | Blocker B1 |
| X07 | 2026-12-18 | 03 §3.2 的 H／§3.3 的 L 為建立 setup 的必要條件 | P | 見 R7 |
| X08 | 2026-12-18 | Manual `RUNNING` 不代表後端自走時鐘 | P | 見 R5 |

## 免費部署的已知限制（X02）

- Render Free：15 分鐘無流量休眠，喚醒約 1 分鐘；每月 750 instance hours；無持久磁碟；資源很小。
- Neon Free：每專案 1 GB、每月 100 CU-hours、閒置 5 分鐘暫停。
- 以上數字為 2026-12-18 查閱官方文件所得，平台可能調整。
- 02 §7 的效能目標在免費主機上不保證。
