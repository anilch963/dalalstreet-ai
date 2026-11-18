# syntax=docker/dockerfile:1.7
# Targets:
#   dev   - Vite dev server (docker compose):   docker build --target dev .
#   prod  - static build served by unprivileged nginx (non-root, port 8080):
#           docker build --build-arg VITE_API_BASE_URL=https://api.example.com .
# On Azure the same `npm run build` output is deployed to Static Web Apps instead
# (see .github/workflows/deploy.yml); the prod target is for any container host.

FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci

FROM deps AS dev
COPY . .
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]

FROM deps AS build
COPY . .
ARG VITE_API_BASE_URL
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine AS prod
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
USER 101
EXPOSE 8080
