# Strokely

Canvas LMS の課題を取得し、各メンバーに「自分が未提出の課題だけ」を締切前に通知するアプリ。iPhone アプリ（App Store で配布）と Web 版がある。
旧名は「課題リマインダーPWA」（リポジトリ名は `strokely`。サーバーのフォルダと Docker のボリューム名は `kadai-pwa` のまま変えない）。
旧 LINE bot（DigitalOcean 版）の作り直し。**仕様の正本は `docs/spec.md`（iOS ネイティブアプリの詳細実装設計の正本は `docs/ios_design.md`）**。実装前に必ず該当セクションを読むこと。

## 構成（詳細は spec の「システム構成・技術スタック」および `docs/ios_design.md`）
- frontend: React + TypeScript + Vite + vite-plugin-pwa
- ios: Swift 6 + SwiftUI + GRDB.swift + XcodeGen（Apple Developer Program で App Store 配布。GitHub Actions でビルド。手順は `docs/app_store.md`）
- backend: Python 3.12 + FastAPI + APScheduler + pywebpush
- DB: SQLite（WAL モード, busy_timeout 5秒）+ SQLAlchemy + Alembic
- 実行: Docker Compose（Caddy + backend）、ホスティングは Oracle Cloud Always Free、ドメインは DuckDNS

## 進め方
- `docs/spec.md` の「開発ステップ」を **0 から順に 1 ステップずつ** 進める。完了条件を満たすまで次に進まない
- 各ステップの開始時に計画を示し、確認を取ってから実装する
- ステップが終わったら完了条件の確認結果を報告し、Git にコミットする（1 ステップ = 1 コミット以上）
- コミット前に `git status` と `git diff --cached --stat` で、ステージしたファイルがこのステップの変更だけか確認する（無関係な未コミット変更を混ぜない。新しいファイルの add 漏れに注意）。push の前に `sh scripts/check_clean_build.sh`（HEAD だけで tsc・テストを実行）が通ること。`git config core.hooksPath .githooks` で pre-push に自動実行される
- 仕様と違う実装が必要になったら、勝手に変えずに理由を添えて相談する。合意したら `docs/spec.md` も更新する

## 守るルール
- テーブルの作成・変更は必ず Alembic のマイグレーションで行う。手動でテーブルを作らない
- コンテナ起動時に `alembic upgrade head` を自動実行する
- uvicorn は **ワーカー 1 つ**。APScheduler のジョブは `max_instances=1`, `coalesce=True`
- 時刻は DB ではすべて UTC、画面と通知文では日本時間（Asia/Tokyo）
- 通知判定は「1 回の判定で同じ人への通知は 1 つにまとめる」。現在時刻を引数で渡せるようにし、単体テストを書く
- Canvas への同時リクエストはアプリ全体で最大 4 本（`CANVAS_REQUEST_CONCURRENCY`。うち 1 本は優先操作用に空け、通常の取得は 3 本まで）。制限・エラー時は間隔を 2 倍ずつ延長（運用者の取得は最大 10 分、メンバーの取得は人ごとに最大 2 時間）。取得ジョブどうしは、アプリ全体で 1 つの錠で重ねない。詳細は `docs/spec.md`
- 秘密情報（CANVAS_TOKEN, CANVAS_TOKEN_KEY, VAPID 鍵など）は `.env` のみ。`.env` は絶対にコミットしない。`.env.example` を最新に保つ
- 他のメンバーの提出状況や名前は、本人以外の画面・通知に出さない。**ただし運用者（このアプリを管理する本人）は例外とし、運用目的で他メンバーの提出状況・名前・学籍番号などを確認できる**
- 例外：小テストの「みんなの回答」（`QUIZ_ANSWER_SHARING_ENABLED`）に限り、連携済みメンバー同士で氏名（表示名）・得点・各設問の回答を見られる。通知には出さない。保存するのは提出済みの人の回答と得点だけで、トークンは含めない。詳細は `docs/spec.md`
- 例外：大学からのお知らせ（運用者のポータルに届いた「お知らせ」）のうち、学生全体など多くの人（宛先の学生 300 人以上）に送られたものに限り、メンバーに見せてよい。少人数あて・学生呼出・伝言は出さない（運用者が個別に出す・隠すを決められる）。詳細は `docs/spec.md`「大学ポータルの取り込み」
- 例外：カレンダーの予定の参加者に限り、登録しているメンバー同士で表示名を見られる（予定を作る時のメンバーの一覧と、予定の参加者）。表示名だけで、提出状況などは出さない。詳細は `docs/spec.md`
- メンバーの Canvas トークンは常に暗号化して保存する（平文で保存・ログ出力しない）。運用者は必要な場合に限り復号して取り出してよいが、暗号化による保存自体は維持する。メンバーの大学 ID・パスワードを預かる機能は作らない
- 学部時間割（Google スプレッドシート）は、運用者の大学 Google アカウントで許可した **読み取り専用** の更新トークンで読む。Google への問い合わせは 1 日 1 回（失敗時だけ 30 分から 2 倍で最大 6 時間の間隔で再試行）。トークンは `.env` のみ。取った値は教室・曜日時限などの表示と変更通知にだけ使う
- 大学のポータルは、**運用者本人の** 大学 ID・パスワードを `.env` にだけ置いて自動でログインして読んでよい（2026-12-11 利用者の判断で変更。個人と少数の友人だけの利用が前提）。使うのは教室変更・休講などの授業の連絡と、大学からのお知らせを読むことだけで、読む以外の操作（申請・登録・送信・削除）はしない。取り込みは朝7時と夕方17時（`PORTAL_SYNC_TIMES`）。ID・パスワードはログ・画面・DB に出さない。問い合わせは少なく（間隔を空け、失敗したら止まる）。メンバーの大学 ID・パスワードは預からない
- 教室は講義コード（Canvas の course_code の末尾）で引く。複数の教室が並ぶ行は「班などで分かれる候補」なので、決め打ちせず「A または B」と出す
- UI の文言は日本語

## バックアップ（デプロイのたびに必ず）
- 本番の `docker compose up -d --build` の前に、VM で `sudo ./scripts/backup.sh --full` を動かし、GitHub の非公開リポジトリまで届いたことを確かめる（授業資料も含めて全部。5分ほど）。失敗したらデプロイしない。詳細は `docs/deploy.md`「9. バックアップ」
- バックアップの置き場には暗号化したものだけを送る。合言葉（VM の `/root` と運用者の控え）と GitHub の鍵（VM の `/root` だけ）は、リポジトリや `.env` に書かない

## パッチノート（デプロイのたびに必ず）
- デプロイの前に、`backend/app/patch_notes.json` の先頭へ最新の1件（利用者向けの言葉・日本語）を足す。`notify: true` は最新の1件だけ、古い件は `false`
- パッチノートの通知は全員宛てで取り消せない。**ユーザーが明示的に指示するまで `PATCH_NOTIFY_ID` を設定しない**。先に `POST /api/patch-notes/test-push` で運用者だけに試し送りして内容を確認する。詳細は `docs/spec.md`「パッチノート」

## 環境変数（.env）
- `CANVAS_BASE_URL`, `CANVAS_TOKEN`
- `SYNC_INTERVAL_SEC`（初期値 60）
- `CANVAS_REQUEST_CONCURRENCY`（初期値 4。Canvas への同時通信の上限）, `QUIZ_MONITOR_CONCURRENCY`（初期値 3。小テスト監視で同時に見る人数）
- `CANVAS_TOKEN_KEY`（メンバーのトークンを暗号化する Fernet 鍵。空なら連携機能は無効）, `MEMBER_SYNC_INTERVAL_SEC`（初期値 900）, `UNDATED_CHECK_ALL`（初期値 true）
- `UNBLOCK_COURSE_IDS`（解答表示版を作るコースID、カンマ区切り。空なら無効）, `UNBLOCK_NAME_CONTAINS`（初期値 学生配布。ファイル名に含まれる資料だけ処理）
- `MATERIAL_BACKUP_ENABLED`（初期値 true。全コースの授業資料をロック前にコピーするジョブの止め弁）, `MATERIAL_BACKUP_MAX_MB`（初期値 10240。保存の合計の上限）
- `SCHEDULED_SUBMIT_ENABLED`（初期値 true。予約提出のジョブの止め弁）
- `QUIZ_IN_APP_ADMIN_ONLY`（初期値 true。true の間は運用者だけが小テストのアプリ内受験を使える。試験が済んだら false）
- `PATCH_NOTIFY_ID`（初期値 空。パッチノートを全員に通知する対象の id。**通知は取り消せないので、デプロイ後に運用者が明示した時だけ送る**。送り終えたら空に戻す）
- `QUIZ_ANSWER_SHARING_ENABLED`（初期値 false。小テストの「みんなの回答」（他メンバーの回答の保存・集計・詳細表示）の止め弁）
- `QUIZ_SHARING_ENABLED`（初期値 false。公開済み小テスト結果を連携した全員分から毎分取得し、正答の共有・全問正解の通知を有効にする止め弁）
- `QUIZ_IN_APP_ENABLED`（初期値 false。小テストをアプリ内で受ける機能の止め弁。有効にする前に spec「将来の拡張7」の確認を済ませる）
- `TOKEN_AUTO_EXTEND_ENABLED`（初期値 true。トークンの期限の自動延長の止め弁。全員分）, `TOKEN_EXTEND_BEFORE_DAYS`（初期値 7。残りがこの日数以下になったら延ばす）
- `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`（学部時間割のスプレッドシートを読む OAuth。読み取りのみ。`scripts/google_auth.py` で取る。1つでも空なら取り込みは無効）, `TIMETABLE_SHEET_ID`, `TIMETABLE_SHEET_GID`, `TIMETABLE_SYNC_HOUR`/`TIMETABLE_SYNC_MINUTE`（初期値 12:00 JST）
- `PORTAL_USER_ID`, `PORTAL_PASSWORD`（運用者本人の大学ポータルの ID・パスワード。1つでも空なら取り込みは無効。運用者が自分で書く）, `PORTAL_SYNC_TIMES`（初期値 07:00,17:00 JST）
- `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`
- `APNS_KEY_P8_BASE64`, `APNS_KEY_ID`, `APNS_TEAM_ID`（ネイティブアプリへの通知。1つでも空なら APNs は使わない）, `APNS_TOPIC`（初期値 com.yury99zzz.kadai）
- `IOS_REPO_TOKEN`（初期値 空。以前の配り方（GBox リポジトリ配信）の保護鍵。空なら非公開）
- `SESSION_SECRET`, `DOMAIN`
