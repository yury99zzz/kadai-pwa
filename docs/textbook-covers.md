# 教科書の表紙

サーバーの /data/materials/textbooks/covers/ に、教科書 PDF と同じ名前で拡張子を .jpg にした JPEG（2 MB 以下）を置く。「第03回（11月30日）」などの分冊は回と日付を除いた「やさしい基礎生物学.jpg」を共有する。

画像の追加・差し替え後は、授業画面で教科書一覧を更新する。再ビルドや再起動は不要。ログイン後に /api/textbooks が返す cover_id は画像の内容で変わる。Web と iPhone は /api/textbooks/cover?id=… から取得して端末にキャッシュする。表紙のない本も PDF を開ける。

| 書名 | 表紙画像の出典 |
| --- | --- |
| Unlock 2 Listening, Speaking & Critical Thinking, Second Edition | [AbeBooks 9781108567299](https://pictures.abebooks.com/isbn/9781108567299-us.jpg) |
| Unlock 2 Reading, Writing & Critical Thinking, Second Edition | [AbeBooks 9781108690270](https://pictures.abebooks.com/isbn/9781108690270-us.jpg) |
| やさしい基礎生物学 第3版 | [羊土社 9784758121842](https://www.yodosha.co.jp/jikkenigaku/book/9784758121842/index.html) |
| 理工系学生のための基礎英語Ⅰ | [成美堂 9784791960378](https://www.seibido.co.jp/np/code/9784791960378/) |

Unlock 2 は [Cambridge の第2版の書誌一覧](https://cambridge-university-press.jp/wp-content/uploads/2022/03/Unlock2e-SB_JP_202202.pdf) にある Student’s Book 版を使用。
