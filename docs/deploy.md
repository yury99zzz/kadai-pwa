# デプロイ手順（ステップ5・8）

Oracle Cloud の VM に載せるまでの手順。`docs/spec.md` の「システム構成・技術スタック」と
「運用・監視」に対応する。**VM でやる作業なので、手元の PC からは SSH でつなぐ。**

## 1. VM を作る（Oracle Cloud コンソール）

| 項目 | 値 |
| --- | --- |
| リージョン | 東京（Tokyo） |
| Image | Canonical Ubuntu 24.04 |
| Shape | VM.Standard.A1.Flex / 1 OCPU / 6GB（"Always Free-eligible" の表示を確認） |
| Boot volume | 50GB |
| SSH key | 手元で作った公開鍵を貼る |

「Out of capacity」で作れない時は時間を置いて再試行する。どうしても通らなければ
AMD の `VM.Standard.E2.1.Micro`（1GB）でも動くが、スワップを 2GB 足すこと。

作成後：

1. **従量課金（Pay As You Go）にアップグレード** — Always Free のままだとアイドルで回収される
2. **予算アラートを 100円** で設定
3. **パブリック IP を予約（Reserved）にする** — 再起動で IP が変わると DuckDNS の更新が要る
4. **VCN のセキュリティリストで 80 と 443 を開ける**（0.0.0.0/0 からの TCP）

## 2. VM 内のファイアウォール

Ubuntu の iptables でも塞がっているので、**両方**開ける（spec「運用・監視」）。

```sh
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo netfilter-persistent save
```

自動セキュリティ更新を有効にする：

```sh
sudo apt update && sudo apt install -y unattended-upgrades
sudo dpkg-reconfigure --priority=low unattended-upgrades
```

## 3. DuckDNS

1. https://www.duckdns.org/ で Google などでログインし、好きなサブドメインを取る
2. 現在のトークンと VM のパブリック IP を登録する
3. IP は予約済みなので基本は変わらないが、念のため更新用の cron を入れる：

```sh
mkdir -p ~/duckdns
cat > ~/duckdns/duck.sh <<'EOF'
#!/bin/sh
curl -sk "https://www.duckdns.org/update?domains=<サブドメイン>&token=<トークン>&ip=" > ~/duckdns/duck.log
EOF
chmod 700 ~/duckdns/duck.sh
( crontab -l 2>/dev/null; echo "*/5 * * * * ~/duckdns/duck.sh >/dev/null 2>&1" ) | crontab -
```

## 4. Docker を入れる

```sh
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
exit   # いったんログアウトして入り直す
```

## 5. リポジトリを置いて .env を作る

**scp でファイルを送らない**（所有者の問題で起動しなくなる。spec「旧botからの教訓」）。

```sh
git clone <リポジトリのURL> ~/kadai-pwa
cd ~/kadai-pwa
cp .env.example .env
chmod 600 .env
vi .env
```

`.env` に入れるもの：

```
CANVAS_BASE_URL=https://nu.instructure.com
CANVAS_TOKEN=<Canvas のアクセストークン>
SYNC_INTERVAL_SEC=60
VAPID_PUBLIC_KEY=<手元の .env からコピー>
VAPID_PRIVATE_KEY=<手元の .env からコピー>
VAPID_SUBJECT=mailto:<自分のメール>
SESSION_SECRET=<openssl rand -hex 32 の出力>
DOMAIN=<サブドメイン>.duckdns.org
# メンバーの Canvas 連携のトークンを暗号化する鍵（Fernet）
CANVAS_TOKEN_KEY=<下の注意を参照>
# 省略可（初期値のままでよい）
# MEMBER_SYNC_INTERVAL_SEC=900
# UNDATED_CHECK_ALL=true
```

> **VAPID 鍵は作り直さない。** 作り直すと全員の通知登録が無効になる。
> 手元の `.env` にあるものをそのまま使い、別の場所にもバックアップしておく。
>
> **CANVAS_TOKEN_KEY も作り直さない。** 作り直すと、Canvas と連携している全員の連携が切れる
> （トークンを復号できなくなる）。引っ越しの時は前の `.env` の値をそのまま使う。
> 初めて作る時だけ `docker compose exec backend python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
> で作り、表示された値を手元（パスワード管理アプリなど）にも控える。

## 6. 起動

```sh
docker compose up -d --build
docker compose logs -f
```

起動時に自動で `alembic upgrade head` が走り、画面もビルドされて Caddy が配信する。
Caddy が Let's Encrypt の証明書を自動で取るので、数十秒待ってから
`https://<サブドメイン>.duckdns.org/` を開く。

**最初の招待コード**はログに出る（誰も登録していない時だけ作られる）：

```sh
docker compose logs backend | grep 招待コード
```

このコードで最初に登録した人が運用者になる。以後の招待コードは管理画面から発行する。

## 7. 動作確認

```sh
curl https://<サブドメイン>.duckdns.org/healthz
```

- 200 と `{"status":"ok"}` が返れば取得も動いている
- 最終取得が15分以上前、またはトークンが無効だと 503 を返す

スマホの **4G 回線**（Wi-Fi を切って）で開けることを確認する。

## 8. 監視（UptimeRobot）

1. https://uptimerobot.com/ に無料登録
2. Add New Monitor → HTTP(s)
3. URL に `https://<サブドメイン>.duckdns.org/healthz`、間隔 5分（無料枠の最短）
4. 通知先に自分のメールを設定

これで「VM が落ちた」「Canvas の取得が止まった」の両方に気づける。

## 9. バックアップ

```sh
chmod +x scripts/backup.sh
sudo ./scripts/backup.sh     # 手動で1回試す（backups/ は root 所有になるので sudo）
ls -lh backups/
```

毎日 4:30 に流す：

```sh
( crontab -l 2>/dev/null; echo "30 4 * * * cd ~/kadai-pwa && sudo ./scripts/backup.sh >> ~/kadai-backup.log 2>&1" ) | crontab -
```

**暗号化する。** 合言葉を `/root/.kadai-backup-pass`（`chmod 600`）に置くと、`backup.sh` は DB も `.env` も暗号化したもの
（`app-*.db.gz.enc`・`env-*.bak.enc`）だけを残す。置かないと平文で残る。合言葉は復元に必ず要るので、**手元の PC にも控える**
（バックアップとは別のフォルダ。2026-12-22 から `~/.ssh/kadai-backup-pass`）。

```sh
sudo sh -c 'umask 077; [ -s /root/.kadai-backup-pass ] || openssl rand -base64 33 > /root/.kadai-backup-pass'
```

**VM の外にも必ず残す。** VM が壊れると、中のバックアップも同時に失う。

- **非公開の GitHub リポジトリ（`<owner>/kadai-pwa-backup`）に、VM から直接送る（正の置き場。2026-12-22 合意）**。
  送るのは暗号化済みのものだけ。Git の履歴ではなく Releases に置く（1ファイル 2GB まで・合計の上限なし・古いものを消せる）
  - `data`：DB と `.env`。毎日（`backup.sh`）。30日分
  - `materials`：授業資料の全部（スライドの変換結果を除く）。**アップデートのたび（`backup.sh --full`）** と日曜日。新しい3回分
  - 置き場所が公開になっていたら送らずに失敗する。送った後に中身を照合し、全部届いてから古いものを消す
  - 設定は VM の root だけが読める `/root/.kadai-github-repo`（owner/name）と `/root/.kadai-github-token`。
    トークンは GitHub の「Fine-grained personal access token」で、**このリポジトリの Contents: Read and write だけ**にする。
    運用者が自分で作り、`scripts/set_backup_token.sh` で VM に置く。2026-12-22 に設定し、VM から全部送れることを確認した。
    期限を付けた場合は、切れると送れなくなる。失敗は `~/kadai-backup.log` に出るだけで、通知はしない
- 手元の PC に写す（予備。2026-12-22 から毎日 14:00）：`scripts/pull_backup.ps1` を Windows のタスク スケジューラで動かす。DB と `.env` だけを
  `%USERPROFILE%\kadai-backup` に写し、中身を照合して30日分を残す。結果は同じフォルダの `pull.log`
- Object Storage に送る（任意）：`oci` CLI を設定してから `OCI_BUCKET` を渡す（cron の行にも同じように書く。
  `sudo` で動かす時は、root から `oci` が使える設定になっているかを手で1回確かめる）。
  **DB と平文の `.env` を同じバケットに置くと `CANVAS_TOKEN_KEY` の暗号化の意味がなくなるため、`.env` は平文では送らない。**

### 復元

```sh
# 暗号化したものを元に戻す（合言葉は /root/.kadai-backup-pass か、手元の PC の控え）
openssl enc -d -aes-256-cbc -pbkdf2 -pass file:/root/.kadai-backup-pass -in app-20260928-043000.db.gz.enc | gunzip > /tmp/app.db
openssl enc -d -aes-256-cbc -pbkdf2 -pass file:/root/.kadai-backup-pass -in env-20260928-043000.bak.enc -out .env && chmod 600 .env

docker compose down
docker run --rm -v kadai-pwa_db_data:/data -v /tmp:/restore alpine \
  sh -c "cp /restore/app.db /data/app.db && rm -f /data/app.db-wal /data/app.db-shm && chown 10001:10001 /data/app.db"
docker compose up -d
rm -f /tmp/app.db
```

授業資料は、GitHub の Releases `materials` から同じ日時のもの（`.00`・`.01`…）を全部取って戻す：

```sh
M=/var/lib/docker/volumes/kadai-pwa_db_data/_data/materials
sudo mkdir -p $M
cat materials-20261222-071111.tar.enc.* | sudo openssl enc -d -aes-256-cbc -pbkdf2 -pass file:/root/.kadai-backup-pass | sudo tar -xf - -C $M
sudo chown -R 10001:10001 $M
```

`.env`（VAPID 鍵・`CANVAS_TOKEN_KEY`）も必ず戻す。これがないと全員が通知を登録し直し・Canvas 再連携になる。

## 10. 更新のしかた

```sh
cd ~/kadai-pwa
git pull
sudo ./scripts/backup.sh --full   # 先に全部バックアップする（「バックアップ完了」が出てから進む。5分ほど。アプリは動いたまま）
docker compose up -d --build
```

マイグレーションは起動時に自動で当たる。画面も frontend コンテナが作り直す。

- **Caddyfile を変えた時は `docker compose restart caddy` も行う。** Caddyfile はファイル1つだけをコンテナに渡しているので、`git pull` でファイルが置き換わるとコンテナは古い中身を見たままになる（`caddy reload` だけでは反映されない。2026-09-29 に発生）
- **`/data` の持ち主は 10001**（2026-12-22 から、backend は管理者ではない利用者で動く）。手で `/data` にファイルを置いた時や、
  2026-12-22 より前の版から上げる時は、backend を止めて持ち主を直す：
  `docker compose run --rm --no-deps --user root --cap-add CHOWN --entrypoint chown backend -R 10001:10001 /data`
- 手元からの push は `GIT_SSH_COMMAND="ssh -i ~/.ssh/oracle_kadai_pwa" git push oracle master`
- 画面の古い版のファイル（assets）は14日残る。デプロイ前から開いている画面が、PDF を作る部品などを読み込めるように

### 前のデザインへ戻す（2026-12-24 に新しいデザインへ移行）

サーバー側の処理は2つのデザインで同じなので、画面だけを数秒で入れ替えられる。ログイン・通知・データは変わらない。

```sh
cd ~/kadai-pwa
sudo ./scripts/switch_design.sh old   # 前のデザインへ戻す
sudo ./scripts/switch_design.sh new   # 新しいデザインにする
```

- 前の画面は、イメージ `kadai-pwa-frontend:old-design`・`kadai-pwa-backend:old-design`、Git の印 `old-design`（`d34e607`）で残してある。**消さない**
- 新しいデザインを直してデプロイしたら `sudo docker tag kadai-pwa-frontend:latest kadai-pwa-frontend:new-design` で印を付け直す
- 戻している間に `docker compose up -d --build` をすると、新しいデザインに戻る
- 開いたままの端末は、次にアプリを開いた時に切り替わる（1〜2回開き直すことがある）
- 移行の前の設定（`.env`・Caddyfile・compose・定期実行・証明書・Bark の登録・前の画面）は、暗号化して
  非公開のバックアップ置き場の Releases `before-new-design` に置いた。戻し方は「9. バックアップ」の「復元」と同じ合言葉で
  `openssl enc -d … -in settings-日時.tar.gz.enc | tar -xzf - -C 新しいフォルダ`

## 11. 別の VM へ引っ越す（AMD → ARM など）

DuckDNS の名前（URL）は変わらないので、**メンバーの通知の登録・ログイン・Canvas 連携はそのまま使える**。
止まるのは、古い VM のアプリを止めてから新しい VM で動くまでの数分。

### 引っ越しで持っていくもの
| もの | どこにあるか | 注意 |
|---|---|---|
| DB | 古い VM の Docker ボリューム `kadai-pwa_db_data`（`/data/app.db`） | アプリを止めてから `.backup` で取る（下の手順4） |
| 証明書 | 古い VM の Docker ボリューム `kadai-pwa_caddy_data` | 持っていけば新しい VM ですぐ HTTPS になる（なくても自動で取り直す） |
| `.env` | 古い VM の `~/kadai-pwa/.env` | **VAPID 鍵と CANVAS_TOKEN_KEY を作り直さない**ためにそのまま持っていく |
| コード | 古い VM のベアリポジトリ `~/kadai-pwa.git` | 手元の PC にも同じものがあるので、新しい VM にベアリポジトリを作って push し直す |
| DuckDNS の更新スクリプト | 古い VM の `~/duckdns/duck.sh` | 新しい VM に置き、古い VM の cron からは外す |
| アプリのログ | ボリュームの `/data/logs/` | 必要なら DB と一緒に持っていく（なくても動く） |

### 手順
1. **新しい VM を用意する**：同じ鍵（`oracle_kadai_pwa`）で SSH できること。同じサブネットなら VCN のセキュリティ・リストは設定済み。
   VM の中で「2. ファイアウォール」と「4. Docker」を行う。ARM（24GB）ならスワップは不要、1GB の VM なら必須
2. **コードを置く**：新しい VM で `git init --bare ~/kadai-pwa.git`。手元の PC で
   `git remote set-url oracle ubuntu@<新しいIP>:/home/ubuntu/kadai-pwa.git` → `GIT_SSH_COMMAND="ssh -i ~/.ssh/oracle_kadai_pwa" git push oracle master`。
   新しい VM で `git clone ~/kadai-pwa.git ~/kadai-pwa`
3. **`.env` を移す**：古い VM の `.env` を、ssh 越しに新しい VM の `~/kadai-pwa/.env` へ写し、`chmod 600` にする
   （中身はチャットや画面に出さない）
4. **古い VM のアプリを止めて、DB を写し取る**：ここから新しい VM で動くまでが停止時間。
   `scripts/backup.sh` は動いているコンテナの中で写すので、**止めた後には使えない**。止めた後は同じイメージを一時的に動かして写す：
   ```sh
   sudo docker compose stop backend
   sudo docker compose run --rm --no-deps -T backend python -c "import sqlite3; s=sqlite3.connect('/data/app.db'); d=sqlite3.connect('/data/migrate.db'); s.backup(d)"
   sudo tar -C /var/lib/docker/volumes/kadai-pwa_db_data/_data -czf backups/migrate-data.tgz migrate.db logs
   sudo tar -C /var/lib/docker/volumes/kadai-pwa_caddy_data/_data -czf backups/migrate-caddy.tgz .
   ```
5. **新しい VM に戻す**：2つの tgz を新しい VM に写し、`sudo docker compose create`（ボリュームを作るだけで起動しない）→
   `kadai-pwa_db_data` に展開して `migrate.db` を `app.db` に改名、持ち主を 10001 に直し（「10. 更新のしかた」）、`kadai-pwa_caddy_data` にも展開する
6. **DuckDNS を新しい VM に向ける**：古い VM の crontab から `duck.sh` の行を外す → `duck.sh` を新しい VM に置いて cron に登録し、1回手で実行する
   （`ip=` を空にしているので、実行した VM の IP に向く）
7. **新しい VM で起動する**：`sudo docker compose up -d --build`。Caddy が新しく証明書を取る（DNS が向いてから数十秒）
8. **確認**：`/healthz` が ok、管理画面に入れる（ログインが続いている）、テスト通知が届く、1分ごとの取得が動いている、Canvas 連携の人の取得が動いている
9. **新しい VM の cron とバックアップ**：DuckDNS（5分おき）と毎日のバックアップ（`sudo` 付き）を登録する。
   合言葉 `/root/.kadai-backup-pass`（手元の控えと同じもの）と `/root/.kadai-github-repo` を root だけが読める形で置き、
   `scripts/set_backup_token.sh` で GitHub の鍵を置き直す。授業資料は「9. バックアップ」の「復元」で戻す（手順4の写しには入らない）
10. **手元の PC**：`git remote set-url oracle ubuntu@<新しいIP>:/home/ubuntu/kadai-pwa.git`（手順2でまだなら）
11. **後片付け**：数日様子を見てから古い VM を終了（起動ボリュームも削除）。ARM の自動取得（`~/arm-retry`）を使った場合は、
    cron の行を消し、コンソールの「API キー」からその鍵を削除する

### 記録
- 2026-10-02 0:37〜0:39（JST）に AMD（150.230.218.138）から ARM（141.147.178.122、4 OCPU・24GB）へ引っ越した。停止は約2分。
  新しい VM の時刻も UTC のまま（cron の 4:30 は日本時間 13:30）
- 2026-10-16 に旧 AMD の VM（instance-20260928-2243）を起動ボリュームごと終了した。OCI の API キーは旧 VM 上のものを運用者の PC の `~/.oci/` に移し、
  Claude が請求の確認や VM の操作に使う（権限は運用者と同じ。不要になったらコンソールの「API キー」から削除する）
- Always Free の ARM は 2026-06-15 から 2 OCPU・12GB に半減した。PAYG の本アカウントは 4 OCPU・24GB のまま 10月のコスト 0円（spec の「システム構成」参照）。
  課金が出たら VM を 2 OCPU・12GB に縮小する
