# Strokely

Canvas LMS の課題と予定をまとめて確認するアプリ。未提出の課題を、締切前に本人へ通知する。
個人が運営するもので、大学や Instructure 社の公式アプリではない。

## できること

- 課題の一覧・締切前の通知・提出状況と点数の確認
- 写真や書類スキャンを PDF にまとめた提出、予約提出
- 時間割とカレンダー、授業資料、シラバス検索
- iPhone のウィジェットと Live Activity

## 構成

| 場所 | 内容 |
| --- | --- |
| `ios/` | iPhone アプリ（SwiftUI・GRDB.swift・XcodeGen）。App Store で配布 |
| `frontend/` | Web 版（React・TypeScript・Vite。ホーム画面に追加できる） |
| `backend/` | サーバー（Python・FastAPI・APScheduler・SQLite） |
| `docker-compose.yml`、`Caddyfile` | 本番の実行（Docker Compose と Caddy） |

## 文書

- [仕様書](docs/spec.md)（仕様の正本）
- [iOS の設計書](docs/ios_design.md)
- [Web 版の画面の設計書](docs/design.md)
- [デプロイとバックアップ](docs/deploy.md)
- [App Store への申請](docs/app_store.md)
