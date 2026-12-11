# 大学ポータル（Campusmate）の解析

2026-12-11、運用者のアカウントでブラウザから **読み取りだけ** で調べた結果。申請・登録・送信・削除・コメント登録などの操作はしていない。
生の HTML の見本は `data/portal/`（.gitignore 済み・コミットしない）。個人の成績・出席の値はここに書かない。

- URL：`https://portal.cit.nihon-u.ac.jp/Campusweb/`（トップは `top.do`、スマホ版は `sptop.do`）
- 製品：Campusmate（富士通系。Java/Struts の `*.do`、`jsessionid`、Cookie `FJNADDSPID`）
- 画面は HTML（JSON の API はない）。部品の詳細は jQuery の `ajaxRequest()` で `*.do` に POST して HTML の断片をもらう
- `robots.txt` はない（404）

## ログイン

- `POST /Campusweb/login.do`（`name=loginForm`）
  - `buttonName=login`、`lang=1`、`userId`、`password`
  - ログインボタンは `exec('login', this)`（`buttonName` を入れて submit するだけ）
- 2段階認証・CAPTCHA・CSRF トークンは **ない**（2026-12-11 時点）
- セッションは Cookie（`JSESSIONID`）。ページは `ajax.do`（`keepSession=true`）で延長する仕組みがある
- ログアウト：`POST /Campusweb/logout.do`

## 画面の「合図」（timestamp）

- 多くのフォームに `timestamp`（ミリ秒）の hidden がある。**その画面を表示した時の値でないと「ユーザによってシステムが期待しない操作が行われました」エラー**（戻る・二重送信の防止）
- 自動で取る時は、必ず「一覧の画面を GET → その画面の timestamp と hidden を入れて POST」の順にする
- 詳細（`selectMessg&messgIndex=N`）は **直前に表示した一覧（同じセッション）の行番号**。一覧を取り直すと番号の意味が変わる

## メニュー全体（上のタブ）

| タブ | 画面 | URL | 取れるもの |
|---|---|---|---|
| HOME | トップ | `top.do` | 本日のスケジュール、講義のお知らせ（自分の授業）、大学からのお知らせ、あなた宛のお知らせ、週間スケジュール（自分の時間割、変更は★） |
| 教務掲示 | 教務掲示一覧 | `prtlkkir.do` | **休講・補講・時間割変更（教室変更）。学部全体を検索できる**（下に詳細） |
| 教務掲示 | My時間割 | `prtlmjkr.do` | 自分の履修している時間割（前期・後期、曜日×時限、講義名・教室・教員、講義コード `kougicd`・教室コード `kyositcd`） |
| 履修・成績 | 履修登録・履修確認・履修中止申請 | （期間外は `#`） | 期間中だけ。**操作系なので触らない** |
| 履修・成績 | 成績照会 | `wssrlstr.do` | 科目ごとの単位・評価・年度・期間、単位修得状況（`showCreditAcquirement`）、GPA（`showGpaResult`） |
| 出席 | 出席確認 | `ssekkknr.do` | 開講年度（2014〜）・前期/後期ごと、曜日・時限・講義名、日付ごとの出・欠・遅・早、講義回数・出席回数・出席率。授業状態（休講・補講・時間割変更）のアイコンも |
| シラバス | シラバス検索 | `slbssrch.do` | 年度（2015〜）・講義名・教員名・キーワード・期間・曜日時限・授業形態・カリキュラム・**更新日の範囲（`upddateFrom/To`）** で検索。詳細は `slbssbdr.do?risyunen=&semekikn=&kougicd=` |
| シラバス | お気に入り | `slbsfavr.do` | お気に入りのシラバス |

右のメニュー：

| 画面 | URL | 取れるもの |
|---|---|---|
| メッセージ受信一覧 | `wbasmgjr.do` | 大学からのお知らせ・学生呼出・伝言（種別 `03/04/05`）。タイトル・種別・送信者・受信日時・既読日時、162件（5件ずつ）。**削除などの操作もある画面なので、チェックボックスやボタンは触らない** |
| 公開お知らせ一覧 | `wbaskosr.do` | ログイン前にも見える「Information」。詳細は `showKokaiOshiraseDetail(id)` |
| イベント一覧 | `wbasevtr.do` | 月ごとのイベント（今は空） |
| キャビネット一覧 | `prtlcabu.do` | 資料の置き場（キャンパスガイド・学生課・就職指導課・図書館・ITセンター・学科）。ファイルは `filedownload.do` |
| スケジュール | `wbassdwr.do` | 週間スケジュール（自分の時間割・自分の予定・ToDo）。時間割の詳細は `openJikanFloat(年度,学期,講義コード,時間No,種別,メッセージID,...)` |
| スケジュール登録・ブックマーク登録・メッセージ転送設定 | `wbassdtu.do` ほか | **登録・設定の画面なので触らない**。メッセージ転送設定は、ポータルのお知らせをメールへ転送する機能（自動取得の代わりになりうる） |
| リンク | `linkmenuforward.do?linkUrl=` | 学部HP・図書館・ITセンター・学生メール・Canvas・Google Classroom・授業評価アンケートなどへの外部リンク |

## 講義のお知らせ（トップの部品 `prtlkopr.do`）

- 自分の授業に関係するものだけ。上段：休・補・変（休講・補講・時間割変更）、下段：連・課（講義連絡・レポート課題）
- 種別コード（JS の定数）：休講 `11`、補講 `12`、時間割変更 `13`、講義連絡 `14`、レポート課題 `15`、授業 `16`
- 詳細：`POST prtlkopr.do`（`value(koprIndex)`=行番号、`value(koprMsgsyukn)`=種別コード、`timestamp`、`buttonName`=`selectKyukouMessg`/`selectHokouMessg`/`selectJikanwariMessg`/`selectKougiMessg`/`selectReportMessg`/`selectJyugyouMessg`）
- 詳細の中身（時間割変更の例）：対象の時間割（曜日時限・講義・教員・教室・期間）、メッセージ種別、送信者、時間割変更日、変更後の教室
- 「すべて表示」は `prtlkopr.do?contenam=prtlkopr&buttonName=showAll` → 教務掲示一覧に移る
- **コメント登録（`updateKoprCmntData`）は書き込みなので使わない**

## 教務掲示一覧（`prtlkkir.do`）— 休講・補講・教室変更の本命

- 検索フォーム（`POST prtlkkir.do`、`buttonName=searchMessgList`、その画面の `timestamp`）
  - `values(msgsyucds)`：`11` 休講、`12` 補講、`13` 時間割変更（複数可）
  - **`value(keijijyoken)=1`：「自分に関連のある時間割のみを表示する」。外す（送らない）と学部全体**
  - ほか：講義名 `value(rsunam)`、曜日 `value(yobikn)`（1〜7、Z）、時限 `value(jigencd)`（10〜70、99）、送信元、対象日 `value(taisyDy)`、掲示日 `value(keijdyF/T)`、期間 `values(kikancds)`（01 通年〜11 第４Q、91〜99 他）、掲示期間切れを含む `value(keijijyotai)`、取消を含む `value(torikesi)`、教員、講義コード `value(kougicd)`（前方一致・複数・範囲）、キャンパス `value(campuscd)`
- 2026-12-11 の件数（学部全体・掲示中）：休講・補講・時間割変更で **133件**、うち時間割変更 **67件**。自分に関連のあるものだけだと1件
- 一覧の列：種別 / 講義名（詳細リンク）/ 曜日時限 / 担当教員 / 詳細（休講：対象日・理由、補講：対象日・時限・教室、時間割変更：対象日〜終わり・変更内容）/ 掲示日時
- ページ送り：`doPaging('form','sortMessgList','pageCount',N,'maxCount',10)`。1ページ10件（件数の選択は効かなかった。ページ送りで取る）
- 並べ替え：`?buttonName=sortMessgList&sortNo=msgsyucd|rsunamC|yobijigen|staffNo|keijidy`
- 詳細：`GET prtlkkir.do?buttonName=selectMessg&messgIndex=N`
  - 休講：対象の時間割（曜日時限・講義・教員・教室・期間）、休講日、送信者、休講の理由、補講の実施（あり/なし）、備考
  - 時間割変更：対象の時間割、時間割変更日（から〜まで）、変更後の時間割、**変更後の教室**（複数のことがある）、変更後の教員、備考
  - **講義コード**は「シラバス情報を確認する」ボタンの `slbssbdr.do?risyunen=2026&semekikn=1&kougicd=1212023` から取れる → アプリの時間割（講義コード）と結び付けられる
- 見本：`data/portal/sample_kkir_list_rows.html`、`data/portal/sample_kkir_timechange_detail.html`

## 大学からのお知らせ（トップの部品 `wbasoapr.do`）・あなた宛のお知らせ（`wbasoppr.do`）

- 一覧：トップに5件。全部はメッセージ受信一覧（`wbasmgjr.do`）
- 詳細：`POST wbasoapr.do`（`value(oaprMessgId)`=メッセージID、`timestamp`、`buttonName=showOaprFloat`）
  - 送信者・メッセージ種別・タイトル・本文・URL・添付ファイル（`filedownload.do?sessionFileId=...`）・掲示期間
- **詳細を開くと既読になる**（画面で太字が消え、受信一覧の「既読日時」が入る）。自動で読むと、運用者本人の未読が消える点に注意
- 添付の `sessionFileId` はセッションごとの番号なので、保存して後で使うことはできない

## 公開お知らせ（ログイン不要）

- ログイン前のトップ（`top.do`）の「Information」。ログインなしで取れる
- 詳細は `showKokaiOshiraseDetail(id)`（`wbaskopr.do`）

## JS のコード（`/Campusweb/js/`）

| ファイル | 中身 |
|---|---|
| `main.js` | `exec(buttonName, el, check)`（フォームの `buttonName` を入れて submit）、`doDownload`、`logoutCheck`、チェックボックス操作 |
| `main_jq.js` | `ajaxRequest(url, data, callback, dialogId)`（jQuery で POST、HTML をもらう）、`keepSession` / `keepSessionRequest`（`ajax.do`） |
| `prtal/prtlkopr.js` | 講義のお知らせ：`showKoprUpperDetail` / `showKoprLowrDetail` / `getButtonName`（種別コード → buttonName）/ コメント登録 |
| `wbase/wbasoapr.js`・`wbasoppr.js` | 大学からのお知らせ・あなた宛：`openOaprFloat` / `openOpprFloat`（詳細、既読にする）/ コメント登録 |
| `wbase/wbassddr.js`・`wbassdwr.js` | 本日・週間スケジュール：`openSddrJikanFloat` / `openJikanFloat`（時間割の詳細）、週の移動、予定の登録 |
| `login/login.js` | ログイン画面（Enter で `loginButton` を押すだけ） |
| `design02/common.js`・`theme.js` | 見た目。`ajax.do` を使う |

## 自動で取る時の手順（2026-12-11 に確かめた）

- ログイン：`GET top.do`（ログイン画面）→ `POST login.do`（`buttonName=login, lang=1, userId, password`）→ 応答に `logout.do` があれば成功
- 教務掲示（学部全体）：`GET prtlkkir.do?clearAccessData=true&contenam=prtlkkir&kjnmnNo=142` → その画面のフォームの値に `buttonName=searchMessgList`、`values(msgsyucds)=11,12,13` を入れ、`value(keijijyoken)` を送らずに `POST` → 1ページ10件
  - 次のページ：その画面のフォームの値に `sortMessgList=dummy, value(pageCount)=N, value(maxCount)=10` を足して `POST`（`maxCount=200` は効かない）
  - 詳細：`GET prtlkkir.do?buttonName=selectMessg&messgIndex=i`（i は今のページの中の番号 0〜9）。詳細のあとは `GET prtlkkir.do?buttonName=backJikanList&init=` で同じページの一覧に戻り、そのフォームでページを送る
  - 補講の詳細：補講日・補講を行う時限（「５時限」）・補講を行う教室・補講を行う教員・備考（もとの休講日時・授業形態）
- お知らせ：`GET wbasmgjr.do?clearAccessData=true&contenam=wbasmgjr&kjnmnNo=90` → `changeStateList=dummy, value(pageCount)=1, value(maxCount)=100` で100件 → 行ごとに `buttonName=selectDetail, value(selectDetailIndex)=i` で詳細（**既読になる**）→ 詳細のフォームで `buttonName=changeStateList`（一覧へ戻る。同じ100件のまま）
  - 行のチェックボックス `values(messgIds)` の値がメッセージの番号（削除などに使う欄なので、送らない）
  - 詳細の中の隠れた欄（`mgsrsendlistdialog`）に宛先の一覧があり、「1-5件表示/6983件中」で学生・教職員の人数が分かる（名前は読まない）
  - 添付：`GET filedownload.do?sessionFileId=N`（`application/octet-stream`、ファイル名は UTF-8 のまま `Content-Disposition` に入る）。番号はそのログインの間だけ有効
- 2026-12-11 時点、未読のお知らせが多い（新しい100件のうち既読は数件）。アプリで本文を取ると既読になる

## このアプリでの使い道（案）

1. **教室変更・休講・補講（本命）**：教務掲示一覧を学部全体で検索 → 講義コードでアプリの授業と結び付け → カレンダーと時間割に反映、変更があればその授業を選んでいる人に通知。運用者のアカウント1つで全員分まかなえる
2. **大学からのお知らせ**：一覧（タイトル・日付・送信者）は既読にならずに取れる。本文まで取ると運用者の未読が消える
3. **シラバスの更新**：更新日で検索できるので、変わったシラバスだけ取り直せる
4. 個人の情報（成績・出席・My時間割）は運用者本人のものなので、メンバー向けには使わない

取る時の約束（CLAUDE.md・spec）：読むだけ、間隔を空ける、失敗したら止まる、ID・パスワードはログ・画面・DB に出さない。
