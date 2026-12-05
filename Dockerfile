# Stage 1: build the React frontend
FROM node:22-slim AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY web/ ./
RUN npm run build

# Stage 2: Python API, serving the built frontend
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ ./app/
COPY --from=web /src/web/dist ./web/dist
RUN useradd --system --create-home --uid 10001 querystead
USER querystead
EXPOSE 8080
# Inside the container it listens on all interfaces; docker-compose publishes it on 127.0.0.1 only.
CMD ["sh", "-c", "gunicorn 'app:create_app()' --bind 0.0.0.0:${PORT:-8080} --workers 1 --threads 4 --timeout 60"]
