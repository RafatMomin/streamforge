# syntax=docker/dockerfile:1.7
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN npm run build

# Unprivileged nginx: runs as a non-root user and listens on 8080.
FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime
# Rendered to /etc/nginx/conf.d/default.conf by the image's entrypoint (envsubst).
COPY templates/default.conf.template /etc/nginx/templates/default.conf.template
ENV API_UPSTREAM=api:8000 \
    MEDIA_UPSTREAM=toxiproxy:8666 \
    MEDIA_HOST=seaweedfs:8333
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
  CMD wget -qO- http://127.0.0.1:8080/health >/dev/null || exit 1
