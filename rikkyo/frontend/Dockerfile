# 画面をビルドして /app/dist に出す。compose がその中身を Caddy 用のボリュームに写す。
FROM node:22-alpine

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY tsconfig.json vite.config.ts index.html ./
COPY src ./src
COPY public ./public

RUN npm run build

# 新しい版を上書きで配置する。古い版の assets は消さずに14日残す：デプロイの前から開いている
# 画面（古い版）が、ボタンを押した時に読み込む部品（PDF を作る部品など）を取りに来るため。
# 全部消すと、その部品が見つからず「'text/html' is not a valid JavaScript MIME type」になる
CMD ["sh", "-c", "mkdir -p /out/assets && cp -r /app/dist/. /out/ && find /out/assets -type f -mtime +14 -delete && echo 'ビルド結果を配置した'"]
