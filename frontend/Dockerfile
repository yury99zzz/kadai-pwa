# 画面をビルドして /app/dist に出す。compose がその中身を Caddy 用のボリュームに写す。
FROM node:22-alpine

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY tsconfig.json vite.config.ts index.html ./
COPY src ./src
COPY public ./public

RUN npm run build

# compose 側で `cp` するので、ここでは何もしないのが既定
CMD ["sh", "-c", "rm -rf /out/* && cp -r /app/dist/. /out/ && echo 'ビルド結果を配置した'"]
