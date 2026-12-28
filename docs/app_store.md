# Stroke の App Store 申請

公開予定のプライバシーポリシーは `https://kadai-nu.duckdns.org/privacy.html`。iOS の接続先を基にした URL で、サーバーは ap-tokyo-1、保管はサーバー内7日・GitHub のデータ30日・授業資料3回分（2026-12-28 確認）。配信後に未ログインのブラウザから表示を確認する。

## 教科書の審査準備

Web版ではログインした利用者にサーバーからPDFを配信し、通常のPDF保存と、教材IDと、対応教材の解答・単語を添えたiOS用ファイルの手動ダウンロードを提供する。公開前に対象教材の配信・保存許諾を確認する。iOS版はPDFをダウンロードしない。「授業」から利用者が利用する権利のあるPDFを取り込み、端末内に保存する。長押しや管理メニューで削除できる。PDFや表紙は運営サーバーに送らない。iOS版は同梱の解答と単語を端末から表示し、別途取得しない。アクセスログと申告内容を照合する。申請前に[権利確認の記録](textbook-covers.md)の未確認項目を解決する。

審査メモ　お試しモードではアプリが生成した架空の40ページの教材を「授業」から開き、「単語・解答」でページを選べます。通常のアカウントでは利用権のある教材を「ファイル」から手動で取り込みます。ログイン後のWeb版ではPDFの閲覧・保存ができ、「iOS用」で保存する .strokebook には元のPDFと教材IDに加え、対応教材の解答と単語も入ります。iOS版の「ここからインポート・管理」でこのファイルを選んでください。iOS版は教材や解答・単語をサーバーから取得せず、取り込んだ教材をアップロードしません。

## App のプライバシー

[Apple の申告基準](https://developer.apple.com/app-store/app-privacy-details/)に沿った入力案。「データを収集しますか」は「はい」。下表の各項目は目的を「アプリの機能」、ユーザーへの関連付けを「はい」、トラッキングを「いいえ」とする。端末内だけの処理と、要求への応答に必要な間だけの一時処理は区別する。パスは原則としてサーバーが `backend/app/`、iOS が `ios/` からの相対パス。

| カテゴリ | 選択するデータ | 内容と根拠 |
| --- | --- | --- |
| 連絡先情報 | 名前 | 表示名、予定の参加者、回答提供者。models.py の User、api/events.py、quiz_responses.py の build_detail |
| 識別子 | ユーザーID | アカウント、Canvas ID、連携履歴、再登録ブロック。models.py の User、CanvasLink、CanvasIdentity、CanvasBlock、api/admin.py |
| 識別子 | デバイスID | APNs 端末トークンと端末登録。models.py の IosDevice、api/ios.py、apns_push.py |
| ユーザーコンテンツ | 写真またはビデオ | 選択した写真を PDF に変換して提出。予約分は暗号化保存。KadaiApp/Features/Submission/SubmissionStudioCard.swift、scheduled.py |
| ユーザーコンテンツ | その他のユーザーコンテンツ | 予定・メモ、提出ファイル、自由記述を含む小テスト回答。models.py の CalendarEvent、ScheduledSubmission、QuizResultSnapshot |
| 使用状況データ | 製品の操作 | 最終利用、提出済み・ミュート、回答提供の選択と日時、管理画面での閲覧。models.py の UserSession、UserAssignmentState、User、AdminViewLog |
| 使用状況データ | その他の使用状況データ | 同期状態、通知の送信履歴、自動提出の試行。models.py の IosDevice、Notification、QuizAutoAttempt |
| その他のデータ | その他のデータタイプ | 暗号化した Canvas アクセストークン、履修・教室、点数・採点結果。canvas/token_crypto.py、models.py の CanvasLink、UserCourse、RoomChoice、QuizResultSnapshot |

### 申告を確定する前の確認

- 運用者は api/admin.py の Canvas プロフィール取得で利用者のメールアドレス、学籍番号、ログインIDを確認できる。models.py の AdminViewLog は閲覧内容自体を保存しない。メールを応答後もログや別の仕組みで保管する場合は「連絡先情報 → メールアドレス」も上記と同じ目的・関連付けで選ぶ。
- 大学ポータルのお知らせは運用者宛ての配信物。利用者自身の受信箱を同期する処理ではない。api/portal.py、models.py の PortalMessage を参照。利用者の個別メッセージを保管する運用があれば「ユーザーコンテンツ → メールまたはテキストメッセージ」を再判定する。
- api/ios.py と security.py は登録時の IP アドレスを回数制限に使用。接続ログの保管、外部の障害解析やプロキシでの追加収集は本番構成で確認する。端末内のシラバス検索、端末認証、端末内だけの下書きは収集に含めていない。
- scripts/backup.sh はサーバー内の保存、設定時の Oracle Object Storage と GitHub への送信に対応。暗号化の有無は設定と転送先で異なる。scripts/pull_backup.ps1 は手元への取得用。本番は ap-tokyo-1 で、毎日の backup.sh と非公開 GitHub への暗号化送信を使う。
- 小テスト機能は既存の設定とアカウント権限に依存する。config.py、api/me.py、api/quiz.py、jobs/quiz_auto.py と申請時の稼働設定を照合する。以下の説明は利用可能な機能全体を記載している。

## 審査メモの英語案

Stroke is a Japanese-language assignment and course organizer. On the sign-in screen, tap “アカウントなしで試す（デモ）” (Try without an account). No credentials, Canvas account or network connection are needed. This option is available to everyone. Tap “デモを終了” to leave. All sample records are fictional. Please do not enter real credentials or select personal documents.

1. The first screen asks whether to contribute quiz answers. Choose “提供する” (contribute) or “提供しない” (decline). Both choices let you continue. In live use, consenting lets the server fetch and store previous and future submitted answers and grading results tied to the account. Some existing web users retain a previous sharing setting until they choose again. Turning sharing off stops further collection and use for sharing, but does not erase stored records.
2. In “課題” (Assignments), open “第6回 小テスト” for a Classic quiz. Tap “みんなの回答” to see aggregate responses and “名前と得点” for individual answers and scores. In live use, verified course participants can see contributors’ display names, answers, grading and submission times. The web client also offers bulk entry from verified answers or majority suggestions without contributor names. The native quiz-taking screen supports manual entry.
3. Open “橋の測量（自動提出の見本）” to try the New Quizzes flow. To test automatic submission instead, leave this quiz unstarted, open “メニュー” → “小テスト（β版）”, enable automatic submission and confirm. The sample moves to submitted assignments. Restart the demo to repeat. In live use this separate opt-in allows the server to start eligible unattempted New Quizzes even when the app is closed. It submits only when shared graded answers match every question. Starting may consume an attempt. Scores are not guaranteed. The demo uses local questions and simulated scores.
4. Open “第13回 授業内演習” to build a PDF from a sample image, or “観測記録（予約提出の見本）” to schedule a simulated file submission. Explore “カレンダー” for classes and shared events, and “授業” for course files, syllabus search and a fictional textbook. Open the textbook and tap “授業資料” to overlay a lesson PDF. The sample PDFs were created for the demo.
5. “メニュー” also includes university notices, notification preferences, Canvas and account settings, and a sample administrator view. In live use administrators can view linked student profiles and issue login codes. Account deletion is under “アカウント” → “登録を削除する”.

Live registration uses a Canvas access token. Live features depend on enrollment, account permissions and quiz availability. The demo simulates server actions locally. It does not authenticate with Canvas, open external sites, send notifications, submit real work, change real accounts or run background jobs. The privacy policy link is available on the sign-in screen outside the offline demo.
