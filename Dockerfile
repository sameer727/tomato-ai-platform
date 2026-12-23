# ── Stage 1: build the React admin console ────────────────────────────────
FROM node:22-alpine AS admin-build
WORKDIR /web
COPY apps/admin/package.json apps/admin/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY apps/admin/ ./
RUN npm run build

# ── Stage 2: Python runtime (API services + ops CLI + built UI) ───────────
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt requirements-prod.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-prod.txt

COPY . .
COPY --from=admin-build /web/dist ./apps/admin/dist

EXPOSE 8080 8000 8001 8002
CMD ["uvicorn", "services.edge.app:app", "--host", "0.0.0.0", "--port", "8080"]
