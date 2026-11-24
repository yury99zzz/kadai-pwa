"""教科書 PDF を、アプリでぱっと開ける作りに直す（spec「教科書」）。

ReportLab などで作った、ページの情報が大きな画像の間に散らばっている PDF は、PDF.js が最後のページまで
数える時にファイルのほぼ全体を読んでしまい、開くのに十数秒かかる。ページの情報などの小さなオブジェクトを
圧縮オブジェクトストリームにまとめ直すと、数百KBで開ける（画像は再圧縮しない）。

使い方（サーバーで、教科書を /data/materials/textbooks に置いた後）：
  docker compose exec -T backend python - < scripts/optimize_textbook.py
ページ数・目次・いくつかのページの描画が元と同じことを確かめてから、置き換える。何度流しても安全。
"""

import hashlib
import os
import pathlib

import pymupdf

root = pathlib.Path(os.environ.get("TEXTBOOKS_DIR", "/data/materials/textbooks"))
for src in sorted(root.glob("*.pdf")):
    tmp = src.with_suffix(".optimizing")
    a = pymupdf.open(str(src))
    n, toc = len(a), a.get_toc()
    a.save(str(tmp), garbage=0, deflate=False, use_objstms=1)
    b = pymupdf.open(str(tmp))
    assert len(b) == n and b.get_toc() == toc, "ページ数か目次が変わった"
    probe = sorted({0, n // 4, n // 2, n - 1})
    for i in probe:
        ha = hashlib.sha256(a[i].get_pixmap(dpi=40).samples).hexdigest()
        hb = hashlib.sha256(b[i].get_pixmap(dpi=40).samples).hexdigest()
        assert ha == hb, f"ページ{i + 1}の描画が変わった"
    a.close()
    b.close()
    os.chmod(tmp, 0o644)
    before = src.stat().st_size
    os.replace(tmp, src)
    print(src.name, "OK", n, "pages", before, "->", src.stat().st_size)
