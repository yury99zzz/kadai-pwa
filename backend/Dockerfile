FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=UTC

WORKDIR /app

# pywebpush が使う cryptography のビルドに必要なもの（wheel があれば使われない）
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libffi-dev \
    && rm -rf /var/lib/apt/lists/*

# 授業スライド（pptx）を PDF にするための LibreOffice（Impress だけ）と、日本語・英語のフォント（Carlito は Calibri、Caladea は Cambria と同じ文字幅。無いと幅の広い代わりの字体になり、穴埋めの答えの位置などが崩れる）
RUN apt-get update \
    && apt-get install -y --no-install-recommends libreoffice-impress fonts-noto-cjk fonts-liberation fonts-dejavu-core fonts-crosextra-carlito fonts-crosextra-caladea \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini entrypoint.sh ./
COPY alembic ./alembic
COPY app ./app

# 管理者（root）では動かさない。先生のファイルを変換する LibreOffice も、この利用者で動く。
# 番号は固定：ボリューム /data の持ち主をこれに合わせる（docs/deploy.md「10. 更新のしかた」）
RUN chmod +x entrypoint.sh \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin app \
    && mkdir -p /data \
    && chown app:app /data
USER app

EXPOSE 8000
CMD ["./entrypoint.sh"]
