FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends gcc libpq-dev && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# Install torch's CPU build first, which pip then keeps: PyPI's Linux wheels bundle several GB
# of CUDA libraries. Pass an empty TORCH_INDEX_URL to get those instead.
ARG TORCH_INDEX_URL="https://download.pytorch.org/whl/cpu"
RUN if [ -n "$TORCH_INDEX_URL" ]; then pip install --no-cache-dir torch --index-url "$TORCH_INDEX_URL"; fi \
    && pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chmod +x start.sh
# The `celery` command, unlike uvicorn, does not put the working directory on the import
# path for good, so the worker's own modules (models, core, ...) were found only by luck.
ENV PYTHONPATH=/app

EXPOSE 8000

CMD ["./start.sh"]
