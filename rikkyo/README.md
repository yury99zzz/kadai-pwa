# 立教用の課題リマインダー（別枠で新しく作る）

日大の課題リマインダーPWA（親フォルダ）を、**立教の Canvas 用に別のアプリとして立てる**ための土台。
大学ごとにアプリを分ける（DB・ドメイン・`.env`・招待コードをすべて別にする）ので、日大のデータと**混ざる事故が仕組みの上で起きない**。

> このフォルダは、日大のアプリの**コードの複製（2026-10-20 時点）**。日大のアプリの動きは変えない。
> 立教の Canvas で使えるかの確認（下の「ステップ0」）が済むまでは、動かさない・デプロイしない。

## 先に確認すること（ステップ0）
日大でも最初に Planner API を試した（spec のステップ0）。立教でも、作る前に次を確認する。

| 確認すること | 理由・分かること |
| --- | --- |
| 立教の Canvas の URL（`〇〇.instructure.com`） | `.env` の `CANVAS_BASE_URL` |
| 学生がアクセストークンを発行できるか（プロフィール → 設定 → 新しいアクセストークン） | 大学によっては無効にしている。**できなければ、このやり方は使えない** |
| ログインの形（Google・SAML・学内SSO など）と、トークン発行ページの開き方 | 連携画面の案内文を書き換えるため（日大は Google の SAML） |
| トークンの有効期限の上限 | 日大は最長3か月。期限の通知（`token_expiry`）は API から読むので、そのまま動く |
| 学生の API の利用や、外部アプリへの連携についての大学のルール | 禁止されていないか |
| Planner API（`/api/v1/planner/items`）が、締切・コースID・URL つきで返るか | 取得の中心。日大では 38/38 件で返った |
| 学期の形（コース名・学期名の付け方、セメスターかクォーターか） | 下の「学期（Q）」の作り直しが必要か |
| 運用者になる人（立教の友達）と、その人のトークン | 全体の取得は、運用者のトークンで行う作り |

## 日大専用のもの（立教では作り直す・外す）

| 場所 | 中身 | 立教での扱い |
| --- | --- | --- |
| `backend/app/terms.py`、`course_selection.py` | コース名の「(3Q)」、学期名「2026後学期」から年度・学期・Qを読み、「今のQ」を判定して自動でコースを選ぶ | **立教の学期の付け方に合わせて書き直す**。セメスターなら Q は不要（前期・後期だけにする）。読み取れない大学なら、自動選択をやめて手で選ぶだけにする |
| `models.py` の `QuarterPeriod`、`Course.term_*`/`quarter`、マイグレーション `0004`（2026年度の日程の初期値入り） | Qの期間の表と、コースの年度・学期・Q | 立教の学期に合わせて作り直す（初期値は日大のものなので外す） |
| `api/admin.py`（Q日程）、`AdminPage.tsx`、`CoursesPage.tsx`、`MaterialsPage.tsx`、`schemas.py`、`api.ts` の「今のQ」 | Qの日程の入力画面、「今のQ」の印 | 学期の作り直しに合わせて変える |
| `jobs/member_sync.py`・`api/auth.py`・`api/me.py` の、今のQ・自動チェックの呼び出し | 登録時・連携時に、今のQのコースを自動で選ぶ | 同上 |
| `jobs/unblock.py`、`pdf_unblock.py`、`api/materials.py` の解答表示版、`models.py` の `UnblockedMaterial`、マイグレーション `0008`、`config.py` の `unblock_*`、`main.py` のジョブ | 日大の構造力学の資料の、白い目隠しを外す仕組み | **外す**（立教の資料にはない）。マイグレーション番号の整理が要る（後述） |
| `frontend/src/submission.ts`（と `submission.test.ts`）、`SubmissionPdfCard.tsx` の名前の決め方 | 構造力学の提出ルール（「学生番号下5桁－第〇回－Ｎｏ．〇」） | **立教には同じルールがない**。写真→PDFの仕組み（`pdf.ts`）は使い回せるが、名前のルールは外すか、大学・先生ごとの設定にする |
| 文面：`CanvasLinkCard.tsx` の Google アカウントの案内、`MaterialsPage.tsx` の Print Utility（学校のプリンター）、各所の「日大」「学生番号」 | 日大のログインの形、学校のプリンター | 立教の実際に合わせて書き換える（分からないものは消す） |
| 運用の情報：`docs/deploy-nihon-univ.md`、`docs/spec-nihon-univ.md` | Oracle の VM、DuckDNS のドメイン、日大の運用 | 参考として残す。立教用の spec・手順は別に書く |
| `.env` の中身 | `CANVAS_BASE_URL`、`CANVAS_TOKEN`、`DOMAIN`、鍵（VAPID・Fernet・セッション） | **すべて立教用に新しく作る**（日大のものを使い回さない） |

## そのまま使い回せるもの

| 区分 | 中身 |
| --- | --- |
| Canvas への取得 | `canvas/client.py`（Planner・コース・モジュール・ファイル・提出・自分の提出）、取得ジョブ（`jobs/sync.py`）、1つずつ送る錠、エラー時に間隔を2倍にする仕組み（`jobs/state.py`）、差分の反映、削除の判定 |
| 通知 | 通知の判定（`jobs/notify.py`：24h・3h・1h・新着・ロック解除、まとめ送信、深夜の保留、重複の防止）、Web Push（`push.py`）、送り先の付け直し |
| メンバーと認証 | 招待コード、セッション、端末追加コード、登録・削除、Canvas連携（トークンの暗号化、連携ごとの取得、高速取得、過去分のさかのぼり、トークン期限の通知） |
| 課題の画面 | 一覧（未提出・提出済み・ミュート）、詳細、提出済みの自動判定、出したつもりの検知、採点・コメントの通知、タブの記憶・スクロールの復元 |
| 提出 | アプリから直接提出（アップロード→提出）、予約提出（解放されたら自動で提出）、写真→PDF（`pdf.ts`） |
| 授業資料 | コースの資料の一覧・取り出し・共有、**PDFの閲覧画面（`PdfViewerPage.tsx`）** |
| 基盤 | FastAPI＋SQLite＋Alembic、スケジューラ、Docker、PWA（Service Worker・manifest）、自動更新、ログ・バックアップ（`scripts/`）、テスト一式（378件・画面31件） |

## マイグレーションの扱い（注意）
日大のマイグレーション（`0001`〜`0010`）が、そのまま入っている。立教は**新しいDBで最初から作る**ので、2通りある。
- **A（簡単）：** そのまま使う。日大専用のテーブル（`quarter_periods`、`unblocked_materials`）が、空のまま残る。害はない。
- **B（きれい）：** 日大専用の部分を外してから、`0001` に統合し直す。DBを作る前の、今だけできる。

初めはAで動かし、立教の学期の形が決まったら、Bで整理するのがおすすめ。

## 同じVMで動かす（案）
日大のアプリが 80/443 を使っているので、立教用の Caddy は置かない。日大側の Caddy に、立教のドメインの分を足す。

1. 共有ネットワークを作る：`docker network create kadai-shared`
2. 日大側の `docker-compose.yml` の `caddy` と `backend` に、`kadai-shared` を足す（立教の `docker-compose.yml` は、すでにそうなっている）
3. 日大側の `Caddyfile` に、立教のドメインの分を足す：

```
kadai-rikkyo.duckdns.org {
	encode gzip
	handle /api/* { reverse_proxy kadai-rikkyo-backend-1:8000 }
	handle /healthz { reverse_proxy kadai-rikkyo-backend-1:8000 }
	handle { root * /srv-rikkyo ; try_files {path} /index.html ; file_server }
}
```
（立教の画面ファイルは、`web` ボリュームを日大側の Caddy に `/srv-rikkyo` としてつなぐ）

4. 立教用の `.env`（新しい鍵・新しい VAPID）で `docker compose up -d --build`
5. DuckDNS に、立教用のサブドメインを作る（同じVMの IP）

通知（Web Push）は、**ドメインごとに別の登録**になる。日大のアプリを入れている人が立教のアプリも入れるときは、ホーム画面に別のアイコンとして追加する。

## 作る順（案）
1. ステップ0：上の「先に確認すること」を、立教の友達と一緒に確認する（トークンを発行できるかが最重要）
2. 立教の spec を書く（`docs/spec.md`）。日大の `spec-nihon-univ.md` を元に、学期・提出ルール・文面を直す
3. 学期（Q）まわりを立教の形に作り直す。不要なら外す
4. 日大専用の機能（解答表示版、構造力学の名前のルール）を外す
5. 新しい `.env` と鍵を作り、ローカルで動かして確認する
6. VM に、別のコンテナとして立てる（上の案）
7. 友達（立教）に試してもらう

## このフォルダに入っているもの
- `backend/`、`frontend/`、`scripts/`、`Caddyfile`、`.env.example`：日大のコードの複製（`.env`・DB・バックアップ・`node_modules` は含まない）
- `docker-compose.yml`：立教用に作り直したもの（プロジェクト名 `kadai-rikkyo`、Caddy なし、ポート 8001、共有ネットワーク）
- `docs/spec-nihon-univ.md`、`docs/deploy-nihon-univ.md`：日大の仕様と運用の記録（参考）
- `.env.example`：立教用の注釈を付けたもの

**日大側の変更は、立教に自動では入らない。** 共通部分の不具合の修正は、両方に入れる必要がある（複製なので）。長く両方を動かすなら、共通部分を1つのコードにして、大学ごとの違いを設定にする作りに直すことを、そのとき考える。
