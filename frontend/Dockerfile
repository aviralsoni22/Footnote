# The web page. From the main folder:  docker build -t footnote-page frontend
# Where the load balancer sends /api to the servers itself. Elsewhere, set BACKEND_URL before the build.
FROM node:22-slim AS build
WORKDIR /srv/frontend
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
ARG BACKEND_URL
RUN npm run build && npm prune --omit=dev

FROM node:22-slim
WORKDIR /srv/frontend
COPY --from=build /srv/frontend .
USER node
ENV NODE_ENV=production
CMD ["node", "node_modules/next/dist/bin/next", "start", "-H", "0.0.0.0", "-p", "3000"]
