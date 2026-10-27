# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later

FROM node:22-alpine AS build
RUN npm install -g pnpm@9.15.0
WORKDIR /app
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

FROM nginxinc/nginx-unprivileged:1.27-alpine
# Standardwerte für lokalen Betrieb; Compose überschreibt sie.
ENV MES_OIDC_AUTHORITY=http://localhost:8081/realms/mes \
    MES_OIDC_CLIENT_ID=mes-frontend
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
# Die Entwicklungs-Config aus public/ wird im Container durch nginx ersetzt.
RUN rm /usr/share/nginx/html/config.json
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
    CMD wget -q --spider http://127.0.0.1:8080/ || exit 1
