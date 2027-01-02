# Odoo 18：rootless Podman（Quadlet + systemd）部署

[English](README.md)

以 rootless Podman [Quadlet](https://docs.podman.io/en/v4.9.3/markdown/podman-systemd.unit.5.html)
單元在 `systemd --user` 下執行 Odoo 18 Community 與 PostgreSQL 16 + pgvector 0.8.0。兩個容器都透過
linger 開機自動啟動、當機自動重啟。所有密碼都在安裝時產生並存放於 podman secrets：沒有 `admin` 主控密碼，
本倉庫任何檔案裡也沒有密碼。

> **請立即輪替舊的資料庫密碼。** 直到 2026-09 為止，本公開倉庫的 `docs/DEPLOYMENT_RECORD.md` 內含明文
> `POSTGRES_PASSWORD`，且 `config/odoo.conf` 附帶 `admin_passwd = admin`。目前的程式碼已移除兩者，但該
> 密碼自二月起就是公開的，**必須視為已外洩**。若有資料庫叢集曾以該密碼初始化，請立刻輪替：
> `scripts/rotate-secrets.sh --db`。改寫 git 歷史並不能收回已外洩的值，輪替才是真正的修補。若該值再次
> 出現在倉庫中，CI 會失敗（`tests/leaked-value-scan.py`）。

> **Docker 或 podman-compose 使用者：** compose 部署已移除。最後一版保留在 tag
> [`compose-final`](https://github.com/WOOWTECH/Woow_podman_odoo/tree/compose-final)
> （`git clone -b compose-final https://github.com/WOOWTECH/Woow_podman_odoo.git`）。該 tag 不再維護，
> 且仍含有上述兩個問題。

## 安裝內容

| 項目 | 名稱 | 說明 |
|---|---|---|
| Odoo 容器 | `odoo18-web`（單元 **`odoo.service`**） | `odoo:18.0-20260817`，以 digest 釘版 |
| 資料庫容器 | `odoo18-db`（單元 **`odoo-db.service`**） | `pgvector/pgvector:0.8.0-pg16`，以 digest 釘版，**不開主機埠** |
| 網路 | `odoo18-network` | 私有 bridge |
| Volume | `odoo18-db-data`、`odoo18-web-data` | 與 compose 部署同名 |
| 設定 | `~/.config/odoo18/odoo18.env`（0600） | 由 `scripts/install.sh` 建立；不掛載進任何容器 |
| 憑證 | podman secrets `odoo18-postgres-password`、`odoo18-admin-password`、`odoo18-odoo-conf` | 安裝時產生 |
| Addons | 預設 `~/.local/share/odoo18/addons` | 以**唯讀**方式掛載到 `/mnt/extra-addons` |

單元刻意**不**命名為 `odoo18.service`：`~/.config/systemd/user` 內同名的手寫單元（compose 時代的部署會安裝
一個）優先於 Quadlet 產生的單元，會把新單元默默蓋掉。

`odoo.conf` 從不落地。`install.sh` 會把 `config/odoo.conf.template` 與兩組產生的密碼直接算進
`odoo18-odoo-conf` secret，並以唯讀方式掛載到 `/etc/odoo/odoo.conf`（擁有者 `odoo`、權限 0400）。由於檔案中
已設定 `db_password`，官方 entrypoint 不會再附加 `--db_*` 參數，因此兩組密碼不會出現在環境變數、程序參數或
`podman inspect` 之中。

## 需求

- 有 systemd 與 cgroup v2 的 Linux。已在 Ubuntu 24.04 測試。
- Podman 4.9 以上、rootless（Ubuntu 24.04 內建 4.9.3），另需 `python3` 與 `curl`。
- 擁有容器的使用者需以一般登入工作階段操作（ssh 或主控台，不要用 `su` 或 `sudo -u`）。
- 該使用者需啟用 linger；`install.sh` 會自動啟用，polkit 拒絕時會印出需要執行的那一行 `sudo`。
- Odoo 需要一個空閒埠（預設 18069）。資料庫不開任何主機埠，所以主機上已有的 `127.0.0.1:5432` 不會衝突。
- 映像約 3 GB 磁碟；小型資料庫約 1-2 GB 記憶體。

## 安裝

```bash
git clone https://github.com/WOOWTECH/Woow_podman_odoo.git
cd Woow_podman_odoo
scripts/install.sh                # 第一次：建立 ~/.config/odoo18/odoo18.env 後停下讓你檢查
nano ~/.config/odoo18/odoo18.env  # 選擇性：埠、綁定位址、addons 目錄
scripts/install.sh                # 產生單元、驗證、拉映像、檢查映像帳號、產生 secrets、
                                  # 先啟動資料庫再啟動 Odoo，最後執行 tests/smoke.sh
```

接著開啟 `http://127.0.0.1:18069/`，會直接看到登入畫面。帳號是 `admin`，密碼是這台主機專屬的隨機密碼：

```bash
podman secret inspect --showsecret --format '{{.SecretData}}' odoo18-odoo-admin-password
```

主機上沒有任何資料庫時，`install.sh` 會在 Odoo 啟動前先建好，內容與 Woow PaaS 新開的 Odoo 相同：資料庫
`odoo`、繁體中文、台北時區、台灣、TWD、不放示範資料。只安裝 Odoo 18 本身的初始模組；`config/woow-addons.lock.json`
釘選的 19 個 WoowTech 模組放在「應用程式」，需要時自行安裝。只做一次，需要幾分鐘；中途中斷，下次執行會重新建立。已有資料庫的主機不會被更動。
要用 Email 登入或改資料庫名稱，第一次執行時加上 `--set WOOW_ODOO_ADMIN_LOGIN=me@example.com`，或
`--set WOOW_ODOO_DEFAULT_DB=shop --set 'WOOW_ODOO_DB_FILTER=^shop$'`。

想自己建立資料庫，或要在新主機還原備份時，安裝時不要自動建立：

```bash
scripts/install.sh --set WOOW_ODOO_DEFAULT_DB= --set WOOW_ODOO_ADMIN_LOGIN= \
  --set WOOW_ODOO_DB_FILTER= --set WOOW_ODOO_LIST_DB=True
```

登入頁會出現資料庫管理介面（主控密碼是 `odoo18-admin-password` secret），也可以執行
`scripts/init-db.py --database my_odoo --admin-login me@example.com --lang zh_TW` 建立資料庫並產生管理員密碼。

常用選項：

| 選項 | 作用 |
|---|---|
| `--accept-defaults` | 第一次執行時直接採用範例設定繼續。 |
| `--set KEY=VALUE` | 先把設定寫入 env 檔（可重複），例如 `--set WOOW_ODOO_PORT=28069`。 |
| `--fix-addon-perms` | 對 addons 目錄執行 `chmod -R o+rX`，而不是停下來報錯（見下）。 |
| `--dry-run` | 只產生與驗證、列出會變更的內容，不動任何東西。 |
| `--no-start`、`--no-smoke` | 安裝但不啟動；略過 smoke 測試。 |

重複執行 `install.sh` 是安全的：沒有變更時不重啟任何東西，也不會更換任何密碼。

## 設定

| 鍵 | 預設 | 說明 |
|---|---|---|
| `WOOW_ODOO_BIND` | `127.0.0.1` | Odoo 發布的位址：`127.0.0.1`、本機某個 IPv4 位址，或 `all`。 |
| `WOOW_ODOO_PORT` | `18069` | Odoo 的主機埠。 |
| `WOOW_ODOO_IMAGE` | 空值（預設釘版官方映像） | 可選用附 `@sha256:` digest 的預建 Odoo 映像，供已驗證的 PaaS 模組組合使用；映像須以 uid 100、gid 101 執行 Odoo。私有 registry 先用 Podman 登入，憑證不要寫入此檔。 |
| `WOOW_ODOO_DB_IMAGE` | 空值（釘版 PG16 映像） | 全新實例可選釘版資料庫映像；既有資料卷的 `PG_VERSION` 與映像主版本不同時安裝器會拒絕。 |
| `WOOW_ODOO_GATEWAY_ENABLED` | `False` | 可選 nginx 入口；啟用時 Odoo 必須綁 `127.0.0.1`，入口封鎖 `/web/database/*` 並略去 access log 的查詢字串。 |
| `WOOW_ODOO_GATEWAY_BIND`、`WOOW_ODOO_GATEWAY_PORT` | `127.0.0.1`、`18080` | 可選入口位址與埠；對外服務時先接 TLS 終止層。 |
| `WOOW_ODOO_WORKERS`、`WOOW_ODOO_MAX_CRON_THREADS` | `0`、`1` | 網頁 worker 及排程執行緒；worker > 0 時入口將 WebSocket 轉到 8072。 |
| `WOOW_ODOO_DB_MAXCONN`、`WOOW_ODOO_LIMIT_TIME_*`、`WOOW_ODOO_LIMIT_REQUEST` | 一般預設見設定範例 | 資料庫連線池與請求／排程時間上限；釘版租戶配置帶 PaaS tenant 值。 |
| `WOOW_ODOO_DB_FILTER` | `^odoo$` | 這台主機只提供的資料庫；空值表示全部。 |
| `WOOW_ODOO_EMAIL_FROM`、`WOOW_ODOO_SMTP_*` | 空值／埠 `587`／STARTTLS `True` | 可選寄信設定；登入密碼放 Podman secret `odoo18-smtp-password`（設定頁會代為存入），不可寫入此設定檔。`WOOW_ODOO_SMTP_SSL=True` 是 Odoo 伺服器層的 `smtp_ssl`，代表 STARTTLS（通常搭配 587 埠）；465 埠的 SSL 直連請在 Odoo 的「外送郵件伺服器」設定。 |
| `WOOW_ODOO_LOG_LEVEL` | `info` | Odoo 的 `log_level`：`info`、`warn`、`error`、`critical` 或 `debug`。 |
| `WOOW_ODOO_TZ` | `UTC` | Odoo 容器的系統時區（`TZ`）。Odoo 本身一律以 UTC 運作與儲存時間，畫面依每位使用者在「偏好設定」選的時區顯示；這個值只影響容器內其他程式的時間。 |
| `WOOW_ODOO_ADDONS_DIR` | `%h/.local/share/odoo18/addons` | 以唯讀掛載到 `/mnt/extra-addons` 的主機目錄；`%h` 是你的家目錄。 |
| `WOOW_ODOO_LIST_DB` | `False` | 設為 `True` 會在登入頁顯示資料庫管理介面。 |
| `WOOW_ODOO_DEFAULT_DB` | `odoo` | 主機沒有資料庫時自動建立的名稱；與登入帳號一起留空則不建立。 |
| `WOOW_ODOO_ADMIN_LOGIN` | `admin` | 管理員登入帳號，可用 Email；密碼在 Podman secret `odoo18-<資料庫>-admin-password`。 |
| `WOOW_ODOO_LANG` | `zh_TW` | 首次建庫語言。 |

其他設定（記憶體上限、`proxy_mode` 等）在 `config/odoo.conf.template`。編輯樣板後執行
`scripts/install.sh`，conf secret 會重新算出並重啟 Odoo。
模組路徑同時包含映像內的 `/opt/woow/addons`、`/opt/woow/ha-addons` 與主機唯讀掛載的 `/mnt/extra-addons`；預設官方映像沒有前兩者。
`install.sh` 會從 GitHub 下載 WoowTech 模組到 `~/.local/share/odoo18/woow-addons`，唯讀掛載在最後的 `/opt/woow/public-addons`，
同名時以你自己的模組為準。模組不會自動安裝，只會出現在「應用程式」。升級主機時會下載新版模組，
資料庫裡已經安裝其中的模組時，請用 `scripts/upgrade.sh --update-modules` 升級；沒加這個選項，資料庫仍是舊版，
模組升級前 Odoo 可能回 500，連登入頁都打不開。
2.2.0 以前建立的設定檔維持原值，升級後資料庫管理介面照舊顯示。
PaaS cloud 映像應從有權限的 `paas-odoo-ci` 原始碼及 `Dockerfile.cloud` 建置，透過
`podman image inspect IMAGE --format '{{index .RepoDigests 0}}'` 取 digest 後填入 `WOOW_ODOO_IMAGE`。
若主機已有資料，先改這個設定再執行 `scripts/upgrade.sh --update-modules`，讓升級先做冷備份與單元快照。

### 全新 HA 與 PaaS cloud 模組組合

[功能對照紀錄](docs/HA_PAAS_PARITY_2026-11-10.md) 說明全新實例的實測與尚未對齊之處。PaaS 租戶範本釘住 chart `0.2.26`、cloud 映像 `20261101.1152`、PG17.11；取得 JCR 授權後，在全新空資料卷使用[釘版配置](config/profiles/tenant-cloud.profile)。先填 `WOOW_ODOO_DEFAULT_DB=odoo` 與實際的 `WOOW_ODOO_ADMIN_LOGIN`。tenant 模式以 `postgres` 初始化獨立資料卷，建立受限 `odoo` 角色與 C 排序規則資料庫，僅在全新庫跑一次 `-i base`，並於 web 啟動前設定管理員 secret；之後固定 `db_name=odoo`、`list_db=False`、`dbfilter=^odoo$`。釘版 cloud 映像有 7 顆租戶模組；另有來自較新 CI main、含 13 顆模組的舊候選映像，兩者不可混同。若要再加入公開 HA 的 7 顆範例模組，以有權限的 cloud 映像為底層執行：

```bash
scripts/build-ha-cloud-image.sh <帶-digest-的-cloud-映像> <固定-51856b0-且乾淨的-odoo-addons-checkout> localhost/woow-odoo-ha-cloud:local
```

把腳本輸出的本機 digest 設為 `WOOW_ODOO_IMAGE` 後，以 `scripts/install.sh` 建立新庫。可設定 `WOOW_ODOO_GATEWAY_ENABLED=True`；Odoo 本體仍應綁回圈位址，入口預設為 `127.0.0.1:18080`。這組映像**未包含** PaaS platform 的約 40 顆模組與外部 `woow_paas_platform`；私有 PaaS 原始碼與憑證不會進入公開倉庫。

若既有 tenant 資料卷以 `odoo` 作為 PostgreSQL 初始超級使用者（OID 10），無法直接降權。執行 `scripts/migrate-tenant-db-role.sh`：腳本先備份，再於新卷還原、核對權限與資料後切換，並保留舊卷供回退。此流程已在 rootless Podman 主機實測。

### Addons 與 rootless 權限

在 rootless user namespace 內 Odoo 以 uid 100 執行，主機視之為 *other*，因此每個 addon 檔案需要 `o+r`、
每個目錄需要 `o+rx`；一般 git checkout（0644/0755）本來就符合。addons 以唯讀掛載，而且**不做任何 chown**，
所以你仍以自己的身分編輯與 `git pull`。當 `install.sh` 發現 Odoo 讀不到的檔案時會印出修正指令：

```bash
chmod -R o+rX ~/.local/share/odoo18/addons     # 或：scripts/install.sh --fix-addon-perms
```

刻意不使用 `:U`（podman 對掛載來源做遞迴 chown）：那會在每次啟動時把你的原始碼樹改成 subuid 擁有。舊文件
的 `sudo chown -R 101:101 ./addons` 是雙重錯誤（uid 是 100，且主機 uid 101 不等於容器 uid 101），已移除。

新增或修改 addon 後，重啟 Odoo 並更新模組：

```bash
systemctl --user restart odoo.service
podman exec odoo18-web odoo -c /etc/odoo/odoo.conf -d <資料庫> -u <模組> --stop-after-init --no-http
```

### Secrets

| Podman secret | 內容 | 如何傳入容器 |
|---|---|---|
| `odoo18-postgres-password` | 資料庫角色 `odoo` 的密碼 | 算進 Odoo 設定；一般模式也用於 PostgreSQL 初始設定 |
| `odoo18-postgres-super-password` | tenant 資料庫管理員密碼 | 只掛載於資料庫容器，不給 Odoo |
| `odoo18-admin-password` | Odoo 主控（資料庫管理）密碼 | 不掛載，只算進 conf |
| `odoo18-odoo-conf` | 算好的 `/etc/odoo/odoo.conf` | 唯讀掛載，擁有者 `odoo`、權限 0400 |
| `odoo18-gateway-conf` | 可選 nginx 設定 | 唯讀掛載於入口容器 |
| `odoo18-smtp-password` | 可選 SMTP 登入密碼；尚未設定時是標籤 `io.woowtech.placeholder=true` 的隨機佔位值 | 設定 SMTP 使用者時才算進 Odoo 的私有設定；佔位值永遠不會 |

以 `scripts/rotate-secrets.sh --db` 或 `--admin` 輪替。`--db` 會修改 PostgreSQL 的角色密碼、取代 secret、
重新算出 conf 並重啟 Odoo，全程不把密碼放進指令列。若要自訂值，請在私人終端機執行：

```bash
read -rs -p 'new master password: ' p; printf '%s' "$p" | podman secret create --replace odoo18-admin-password -; unset p
scripts/install.sh
```

### 設定頁（Cockpit）

Cockpit「工具 → 應用軟體 → Odoo → 設定」顯示 `config/settings.json` 裡的設定：時區、記錄等級、寄信
（寄件人、SMTP 伺服器、埠、STARTTLS、帳號與密碼），以及「進階」裡的工作行程數、排程執行緒數、時間與請求上限、
列出資料庫與資料庫篩選。設定頁讀取 `~/.config/odoo18/package-dir`，以你的身分從該目錄執行
`scripts/settings.py`。儲存時會寫入 `~/.config/odoo18/odoo18.env`（SMTP 密碼存進
`odoo18-smtp-password` secret，不寫進檔案，也不會顯示），並在背景執行 `scripts/install.sh` 重新算出 `odoo.conf`、
重新啟動 Odoo；頁面會顯示進度與紀錄的最後幾行。直接編輯設定檔再執行 `scripts/install.sh` 的做法照舊可用。
主控密碼仍用 `scripts/rotate-secrets.sh` 管理。設定頁本身隨 Cockpit 套件（Woow_cockpit）提供；
`scripts/lib/woow_app_settings.py` 是它共用的設定引擎，原樣複製、不可修改。

首次安裝若在建立環境檔後暫停等你確認，安裝程式會先記錄套件目錄，讓你在啟動前就能使用設定頁。
單獨執行安裝程式時，即使指定 `--no-smoke`，也會在成功後記錄目錄。指定 `--no-start` 時會等
`daemon-reload` 成功才記錄。`--dry-run` 不改動路徑。

## 驗證

```bash
tests/smoke.sh          # 單元、健康、埠、HTTP、密碼外洩檢查、conf 權限、主控密碼、pgvector、addons
tests/smoke.sh --quick  # 只檢查單元、健康、埠與 HTTP
```

`tests/smoke.sh` 會檢查兩組密碼都不出現在 `podman inspect`、程序參數、journal、容器日誌或任何受版控的檔案
中，並確認舊的預設主控密碼 `admin` 會被拒絕。

## 升級

保留舊版程式與原目錄，將新版放在另一個目錄，從新版目錄執行升級。切換前先用
`scripts/backup-schedule.sh status` 檢查每日備份計時器。若已啟用，請核對 `odoo18-backup.service`
的 `ExecStart` 路徑。設定頁切換目錄後，計時器仍會呼叫原目錄的備份腳本，請保留它使用的路徑。

```bash
scripts/upgrade.sh                     # 一般模式可加 --update-modules
```

升級預設先備份、保存已安裝的單元，再執行 `install.sh` 並更新已安裝 pgvector 的資料庫。
最後的煙霧測試通過後，設定頁才會切換到新版目錄。安裝、煙霧測試或寫入 `package-dir` 失敗時，
目錄紀錄會維持原狀，升級程式會嘗試放回舊單元並重啟 Odoo。

使用 `--update-modules` 時，模組更新開始後只要有任何失敗（煙霧測試只有一項不過也算），所有資料庫與檔案
都會退回升級前的那一刻。升級前請先知道：

- 這段期間輸入的資料不會留在 Odoo 裡，只存在退回前另外做的那份備份中，路徑顯示在畫面上的
  `pre-restore archive`。請挑沒人使用的時間升級。
- 兩份備份都放在 `~/.local/share/woow-backups/odoo18`。退回過程中，這個目錄請預留一份備份的六倍空間
  （備份不壓縮，大小約等於資料庫 dump 加全部檔案），完成後留下兩份。空間不足時資料庫不會退回，升級程式會明白告訴你。
- 加了 `--no-backup` 只會放回單元，模組更新改過的資料庫不會退回；升級程式會說明這件事，並告訴你登入頁
  還打不打得開。

煙霧測試會打開主機上每個對外資料庫的登入頁（設了 `WOOW_ODOO_DB_FILTER` 時只檢查那一個）。
**所以只要有一個本來就壞掉的舊資料庫，每次升級都會被擋下。** 升級前請逐一打開 `/web/login?db=<名稱>`。
打不開的請先修好；確定不用的，先執行 `scripts/backup.sh` 備份，再到 `/web/database/manager` 刪除（管理介面關閉時改用
`podman exec odoo18-db dropdb -U odoo --force <名稱>`，它的檔案會留在資料卷）。如果只是模組還沒更新才打不開，加上
`--update-modules` 就會修好。

升級途中不要中斷：按 Ctrl-C 或 SSH 斷線都不會自動退回，請在 `tmux` 裡執行。已經中斷的，照下面的方法手動退回。

升級成功後想退回舊版：回到舊版目錄，先執行舊版的 `scripts/install.sh --no-smoke`，再用升級前的備份執行舊版的
`scripts/restore.sh`。順序不能對調：舊資料配新模組打不開網頁，還原會自動取消。

tenant 模式在 web 開放前依映像 digest 與 Odoo core 日期檢查升級；新 digest 先核對 addon 來源，執行有時間上限的 `-u all`，完整驗證模組後才寫完成標記。同 digest 跳過，失敗三次或 core 降版則拒絕。tenant 更換映像時一律用 `scripts/upgrade.sh`，先取得升級前備份。

## 備份與還原

```bash
scripts/backup.sh                      # 停止 Odoo、逐一 dump 每個資料庫、複製 filestore、驗證
scripts/backup.sh --include-secrets    # 另存資料庫、主控與現有首位管理員密碼（請當成密碼保管）
scripts/restore.sh --archive ~/.local/share/woow-backups/odoo18/odoo18-<stamp>.tar --confirm-restore odoo18
```

封存檔包含 `roles.sql`、每個 Odoo 資料庫一份 custom-format dump、整個 Odoo 資料卷（filestore 與 session）、
含映像 digest 的 `metadata.json`，以及 `SHA256SUMS`。封存前與還原前都會驗證
（`scripts/validate-backup.py`：不得有符號連結、不得路徑穿越、檢查校驗碼與 PostgreSQL dump 格式）。

一般模式的還原會刪除並重建封存檔中的資料庫、換掉其 filestore、把資料庫角色密碼設回本機目前的 secret，並進行驗證。
資料庫剛啟動、還沒通過健康檢查時，最多等三分鐘；狀態不健康或沒有執行則直接拒絕。
若在第一次變更之後失敗，會自動還原它在開始時建立的「還原前封存檔」；若連回復都失敗，Odoo 會保持停止，
以免提供混合狀態。不在封存檔中的資料庫不會被動到，並會列出提醒。

tenant 模式使用線上預備還原。`restore.sh` 會連續預備與切換；需要先驗收再切換時使用：

```bash
scripts/restore-online.sh --stage --archive <備份.tar> --request <代號>
scripts/restore-online.sh --switch --request <代號> --confirm-restore odoo18
scripts/restore-online.sh --rollback --request <代號> --confirm-restore odoo18
scripts/restore-online.sh --discard --request <代號> --confirm-restore odoo18
```

預備時正式 web 繼續服務，會驗證封存、映像、模組版本、附件與資料庫身分；預備結果 24 小時後失效。切換時會短暫停止 web／gateway，在同一筆交易中改名資料庫並交換 filestore，再做健康檢查；失敗則嘗試自動回退。成功切換後舊資料保留 24 小時，可用 `--finalize --request <代號> --confirm-restore odoo18` 清除。tenant 還原沿用本機憑證，`--restore-secrets` 僅適用一般模式。

可選用每日備份計時器（台北時間 02:00 起，最多延後三小時以錯開執行）：

```bash
scripts/backup-schedule.sh enable   # 須先啟動健康的 Odoo 資料庫
scripts/backup-schedule.sh status
scripts/backup-schedule.sh disable  # 停用但保留已建立的封存檔
```

計時器執行不含密碼的 `backup.sh --automated`，封存檔驗證後才發布。只輪替自己建立的
`odoo18-auto-*.tar`：保留最新七份，以及最近四個 ISO 週各週首份成功備份。若校驗檔缺失或錯誤，
會停止整批輪替。手動、升級前與還原前備份都不在輪替範圍內。啟用期間請維持本倉庫的路徑；
`uninstall.sh` 會停用計時器。

## 解除安裝

```bash
scripts/uninstall.sh                                     # 移除單元；保留資料
scripts/uninstall.sh --purge --confirm-purge odoo18      # 另外刪除兩個 volume、網路、secrets
                                                         # 與 ~/.config/odoo18
```

`--purge` 是唯一會刪除服務資料的指令，而且會先對兩個 volume 與 env 檔做最後一次冷備份。映像、
手動備份與 addons 目錄一律不刪除；可選的計時器只輪替自己建立的自動備份。

## 從既有 compose 部署遷移

`scripts/migrate-legacy.sh` 會把執行中的 podman-compose／docker-compose `odoo18` 專案（容器
`odoo18-db`、`odoo18-web`，volume `odoo18-db-data`、`odoo18-web-data`，網路 `odoo18-network`，以及
可能存在的手寫 `odoo18.service` 與 `odoo18-health.timer`）搬到本倉庫的 Quadlet 單元。

這是**原地沿用**：單元保留 compose 的名稱（`ContainerName=`、`VolumeName=`、`NetworkName=`），所以
同樣的 volume 與網路會被再次開啟。資料庫不搬、filestore 不搬、釘版映像也不變。舊容器會保留給
`--rollback`。

```bash
scripts/migrate-legacy.sh --dry-run                 # 只做檢查與產生單元，不改任何東西
scripts/migrate-legacy.sh --prepare-only            # 再加上 secrets、映像、熱備份；不停機
scripts/migrate-legacy.sh                           # 正式切換
scripts/migrate-legacy.sh --status                  # 顯示記錄下來的狀態
scripts/migrate-legacy.sh --rollback                # 回到舊的 compose 堆疊
```

常用選項：`--legacy-dir DIR` 把舊 checkout 的 `.env` 與 compose 檔一併封存進備份；`--suffix S` 指定
保留容器的名字 `<name>-legacy-S`；filestore 很大且已有其他備份時可用 `--no-cold-copy` 略過冷
`podman volume export`；`--new-master-password` 不沿用舊的 Odoo 主控密碼而是重新產生；
`--force-capture` 讓本來可以改名的主機改走 capture 路徑；`--fix-addon-perms` 會轉交給 `install.sh`。

**資料從哪裡讀。** 遷移需要的每個值都取自**執行中的容器**，而不是 checkout：實際部署的目錄未必是本倉庫
描述的那一份——在 `woowtechopenclaw` 上，`.env` 裡根本沒有任何設定。發布位址取自 `odoo18-web` 的
`8069/tcp` 綁定，addons 目錄與兩個 volume 名稱取自它的掛載，`list_db` 與主控密碼取自容器真正讀取的
`odoo.conf`。

**唯一無法重新產生的是資料庫密碼。** `POSTGRES_PASSWORD` 與 `POSTGRES_PASSWORD_FILE` 只有在初始化
**空的** volume 時才會被讀取，所以被沿用的 `odoo18-db-data` 裡的 `odoo` 角色仍然使用當初建立時的密碼。
腳本會從執行中的容器讀出該密碼（兩種形式都支援），並在任何停機開始前，用 TCP 連線**實際驗證**它能通過
認證——這正是新的 `odoo.conf` 的連線方式——再寫入 `odoo18-postgres-password` secret。驗證不過就直接
拒絕，不會只給一則警告。

**主控密碼。** 舊 `odoo.conf` 若是自動產生的 `admin_passwd`，會被沿用到 `odoo18-admin-password`
secret；若缺漏或是眾所周知的預設值（本倉庫 `compose-final` 標籤出貨的就是 `admin`），則**不會**沿用，
改由 `install.sh` 重新產生——`tests/smoke.sh` 會斷言 `admin` 必須被拒絕。新值可用
`podman secret inspect --showsecret --format '{{.SecretData}}' odoo18-admin-password` 讀出。

**沒有任何資料庫是正常狀態。** 從未建立過租戶資料庫、只有 `postgres` 與樣板資料庫的堆疊（也就是
`woowtechopenclaw` 目前的樣子）可以正常遷移。角色 dump 仍然會做（那裡面才有被沿用 volume 當初的密碼），
資料庫數量也會記錄下來，好讓遷移後的比對有明確依據。

**它拒絕而不猜測的情況。** 舊容器不存在或沒在執行；舊容器已由本單元管理；Quadlet 單元已經安裝；volume
或網路名稱與單元釘住的不同（沿用會安靜地開在空資料庫上）；addons 目錄不可讀；有別的容器佔用同一個主機
連接埠；舊堆疊停止後連接埠仍被綁住；Odoo 或 PostgreSQL 主版本與釘版不同；資料庫角色不接受該密碼；以及
已經記錄過切換後再跑第二次。

**舊容器如何保留**（STANDARD 7a）。要嘛改名為 `<name>-legacy-<suffix>` 並保持停止，要嘛——當使用者單元
`podman-restart.service` 已啟用**且**某個舊容器的重啟策略剛好是 `always` 時，因為
`podman start --all --filter restart-policy=always` 會在下次開機把它叫醒，讓第二個 PostgreSQL 開啟
`odoo18-db-data`——就先 capture 進備份目錄再移除。`ql_rollback_strategy` 依主機的真實狀態判斷，絕不看
主機名稱，`--dry-run` 也會報告將走哪一條路。capture 在準備階段完成，也就是停機之前。`odoo18-db` 與
`odoo18-web` 目前都是 `unless-stopped`，所以兩台主機現在都判定為 `rename`；`--force-capture` 用來演練
另一條路徑。

**備份內容**（`~/.local/share/woow-backups/odoo18/migrate-<時間戳>/`，0700）：`roles.sql`、
`databases/<db>.dump` 與 `COUNT`、`LIST`，兩個 volume 的冷 `podman volume export`、`inspect.json`、
舊的 `odoo.conf` 與單元檔、`volume-fingerprints`、`precheck.txt` 與 `SHA256SUMS`；走 capture 路徑時
另有 `legacy-container/`。

**沿用會被證明，而不是假設。** 兩個 volume 的 `CreatedAt` 與磁碟 inode 會在切換前記錄、在 `install.sh`
之後比對。若新容器並非開在舊 volume 上，遷移會失敗並自動回復，而不是報告一個健康但坐在空資料庫上的
Odoo。

**停機時間**由腳本自行量測（從停止舊堆疊到 `install.sh` 返回），結束時印出，並記錄成 `--status` 裡的
`DOWNTIME_S`。

### 回復

```bash
scripts/migrate-legacy.sh --rollback
```

它會停止並移除 Quadlet 單元（volume、網路與 secrets 都保留，因為兩邊共用），移除本倉庫單元留下的容器，
把舊容器帶回來——改名回去，或是從 capture 以原本的重啟策略重建——重新啟用先前停用的舊單元，先啟動資料庫
再啟動 web，然後等待舊位址的 `/web/health`。切換失敗時會自動回復，除非指定了 `--no-auto-rollback`。

### 觀察期結束後

Quadlet 堆疊穩定執行一段時間之後，移除舊容器——**先移除 web**，因為 `odoo18-web` 帶著
`--requires=odoo18-db`，podman 會拒絕移除被別人依賴的容器：

```bash
podman rm odoo18-web-legacy-<suffix> odoo18-db-legacy-<suffix>
```

接著移除手寫的 `odoo18.service`、`odoo18-health.service` 與 `odoo18-health.timer`（這也一併淘汰每 10
秒觸發一次的健康檢查），以及舊的 `.runtime/` 目錄——其中的 secret 檔請用 `shred`，密碼現在存放在 podman
secret store。遷移備份請保留到確認無虞為止。

## 檔案

```
quadlet/                      帶 @@VAR@@ 標記的 Quadlet 單元；quadlet/render-vars 為白名單
config/odoo18.env.example     ~/.config/odoo18/odoo18.env 的範本
config/odoo.conf.template     算進 odoo18-odoo-conf secret（不落地）
config/settings.json          Cockpit 設定頁的欄位清單（協定 v2）
scripts/settings.py           設定頁執行的程式；只負責啟動下方的設定引擎
scripts/install.sh            安裝／更新，也是「套用我的變更」指令
scripts/upgrade.sh            備份、單元快照、安裝、pgvector 更新、smoke、失敗回復
scripts/backup.sh restore.sh  經驗證的封存檔；另有 validate-backup.py、make-roles-idempotent.py
scripts/rotate-secrets.sh     輪替資料庫與主控密碼
scripts/migrate-legacy.sh     沿用執行中的 compose 部署；含 --rollback、--status
scripts/legacy-helpers.sh     migrate-legacy.sh 專用的輔助函式（刻意不放進 common.sh，後者在四個
                              倉庫之間的設定區塊以下是逐位元組相同的）
scripts/lib/                  內嵌的 quadlet-lib 與設定引擎 woow_app_settings.py（都請勿修改；CI 會檢查雜湊）
tests/dryrun.sh               產生單元 + Quadlet 4.9.3 dry-run + systemd-analyze verify（CI 與本機）
tests/run.sh                  驗證器、角色前處理、樣板與設定頁（tests/test_app_settings.py，不需 podman 與 systemd）的 Python 單元測試
tests/migrate-model.sh        釘住遷移行為：兩條回復路徑、依賴順序、無資料庫的情況、沿用證明
                              （podman 與 systemctl 皆為測試替身）
tests/smoke.sh                主機上的安裝後檢查
tests/lint-repo.sh            憑證掃描、外洩值閘門、映像釘版一致性、README 檢查（CI）
docs/plans/                   設計歷史，包含本倉庫所承接的加固版部署
```

## 疑難排解

| 症狀 | 檢查 |
|---|---|
| `install.sh` 說 `odoo18.service` 正在執行 | compose 時代的部署仍在跑，請先完成遷移章節。 |
| `install.sh` 說有容器存在且不受管理 | 用印出的指令改名，或備份後移除。 |
| `install.sh` 說資料庫角色不接受記錄的密碼 | volume `odoo18-db-data` 先前已初始化，因此仍沿用當初的密碼（`POSTGRES_PASSWORD_FILE` 只在空 volume 上生效）。請執行 `scripts/rotate-secrets.sh --db`。 |
| Odoo 啟動後因資料庫錯誤結束 | `journalctl --user -u odoo.service -n 100`。首次啟動時資料庫可能仍在初始化，Odoo 會重試，systemd 也會重啟它。 |
| 資料庫管理介面出現 `Access Denied` | 請用 `odoo18-admin-password` secret，而不是 `admin`。 |
| 看不到某個 addon | 對 addons 目錄執行 `chmod -R o+rX`，再重啟 `odoo.service` 並更新模組。 |
| 登出或重開機後單元消失 | `loginctl show-user $USER -p Linger` 必須是 `yes`。 |
