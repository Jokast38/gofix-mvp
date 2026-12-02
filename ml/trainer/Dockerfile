# GoFix VISION trainer (CPU). Build context: repository root.  See ml/README-training.md
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 WORK_DIR=/work PUBLIC_DATASET=/public/dataset
WORKDIR /app
# PyTorch CPU wheels (no CUDA: ~5x smaller image). On a machine with an NVIDIA GPU, use the CUDA index instead.
RUN pip install --no-cache-dir torch==2.12.1 torchvision==0.27.1 --index-url https://download.pytorch.org/whl/cpu
COPY ml/trainer/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10003 --create-home trainer && mkdir -p /work && chown trainer /work
COPY ml/vision/train.py ml/vision/predict.py ml/vision/textmodel.py ml/vision/taxonomy.py ./
COPY backend/app/data/vision_problems.py ./
COPY ml/trainer/pipeline.py ml/trainer/app.py ./
USER trainer
# ImageNet weights are downloaded once into the work volume
ENV TORCH_HOME=/work/torch
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
