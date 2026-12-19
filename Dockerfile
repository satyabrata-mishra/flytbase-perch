# One container: the Next.js dashboard is built to static files and served by FastAPI.
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ENV NEXT_PUBLIC_API_BASE=""
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=web /web/out ./static
ENV PORT=8000
# ANTHROPIC_API_KEY is optional: without it the app serves cached AI output and template triage.
CMD ["sh", "-c", "uvicorn perch.api:app --host 0.0.0.0 --port ${PORT}"]
