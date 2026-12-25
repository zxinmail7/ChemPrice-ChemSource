# ---- 阶段 1：构建 React + Vite 前端 ----
FROM node:20-alpine AS frontend-builder
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
ARG VITE_PEER_APP_URL=""
ENV VITE_PEER_APP_URL=$VITE_PEER_APP_URL
RUN npm run build

# ---- 阶段 2：运行 FastAPI 后端并托管前端 dist ----
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ ./backend/
COPY data/cleaned/ ./data/cleaned/
COPY data/rag_sample_kb.json ./data/rag_sample_kb.json
COPY --from=frontend-builder /build/dist /app/frontend/dist
RUN mkdir -p /app/data/trace

EXPOSE 8020
CMD ["uvicorn", "main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8020", "--proxy-headers"]
