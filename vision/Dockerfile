# GoFix VISION inference (image model + text model). Build context: repository root.
#   docker compose --profile vision up -d --build vision
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1
WORKDIR /app
COPY vision/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10002 --no-create-home vision
COPY ml/vision/predict.py ml/vision/textmodel.py vision/app.py ./
USER vision
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
