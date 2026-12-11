# File Path: frontend/Dockerfile
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.2

FROM node:22-alpine

WORKDIR /app

COPY package.json package-lock.json /app/
RUN npm ci --no-audit --no-fund

COPY . /app

EXPOSE 5173

CMD ["npm", "run", "dev"]
