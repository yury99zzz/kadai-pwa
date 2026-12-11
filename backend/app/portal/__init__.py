"""大学ポータル（Campusmate）の読み取り。運用者本人の ID・パスワード（.env）でログインし、読むだけ。

- parse: 画面の HTML を読む（純粋な関数。テストは見本の HTML で行う）
- client: ログイン・画面の取得（間隔を空けて 1 つずつ）
解析の記録は docs/portal_analysis.md。
"""
