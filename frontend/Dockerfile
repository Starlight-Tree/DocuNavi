# 画面（Next.js）を Cloud Run（docunavi-web）に載せるイメージ。ビルドの文脈は frontend/（cloudbuild.yaml）。
# standalone の出力だけを載せる。接続先はビルド時に埋め込む（next.config.ts）ので、どれも公開してよい値だけを渡す。
FROM node:24-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund --ignore-scripts

FROM node:24-slim AS build
WORKDIR /app
ARG NEXT_PUBLIC_API_BASE_URL
ARG NEXT_PUBLIC_STREAM_BASE_URL
ARG AUTH_PROXY_TARGET
ARG FILE_PROXY_TARGET
ENV NEXT_TELEMETRY_DISABLED=1 \
    NEXT_OUTPUT=standalone \
    NEXT_PUBLIC_AUTH_ENABLED=1 \
    NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL \
    NEXT_PUBLIC_STREAM_BASE_URL=$NEXT_PUBLIC_STREAM_BASE_URL \
    AUTH_PROXY_TARGET=$AUTH_PROXY_TARGET \
    FILE_PROXY_TARGET=$FILE_PROXY_TARGET
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# 渡し忘れると、接続先が空の画面ができる。ビルドの前に止める
RUN : "${NEXT_PUBLIC_API_BASE_URL:?}" "${NEXT_PUBLIC_STREAM_BASE_URL:?}" "${AUTH_PROXY_TARGET:?}" "${FILE_PROXY_TARGET:?}" && npm run build

FROM node:24-slim
WORKDIR /app
# HOSTNAME は、Docker がコンテナの名前を入れる。0.0.0.0 にしないと、外から届かない
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=8080
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 8080
CMD ["node", "server.js"]
