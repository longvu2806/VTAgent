# VTAgent service image: the API (main_api.py) and the ingest worker (main_worker.py) run from it.
#   docker build -t vtagent .                       # reranker on the CPU (laptop, Ollama on the host)
#   docker build --build-arg RERANK=gpu -t vtagent .  # reranker on the GPU (with docker-compose.gpu.yml)
# The models are not in the image: vLLM or Ollama serve them, and the tokenizer and the reranker are downloaded
# once into the hf-cache volume (HF_HOME) at first start.

# The web UI, built once; the API serves it at /.
FROM node:24-slim AS web
WORKDIR /web
RUN corepack enable
COPY web/package.json web/pnpm-lock.yaml web/pnpm-workspace.yaml web/.npmrc ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm build

FROM python:3.11-slim

ARG RERANK=cpu
ARG ORT_VERSION=1.30.0
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1 PIP_NO_CACHE_DIR=1 HF_HOME=/cache/hf

WORKDIR /app
COPY requirements-service.txt .
RUN pip install -r requirements-service.txt \
 && if [ "$RERANK" = "gpu" ]; then \
      pip uninstall -y onnxruntime && pip install "onnxruntime-gpu[cuda,cudnn]==${ORT_VERSION}"; \
    fi

COPY config.py observability.py service_factory.py main.py main_api.py main_worker.py ./
COPY core/ core/
COPY services/ services/
COPY api/ api/
COPY --from=web /web/dist web/dist

# Not root. The volumes mounted at /data and /cache take the ownership of these folders when first created.
RUN useradd --uid 1000 --create-home vtagent && mkdir -p /data/blobs /data/work /cache/hf \
 && chown -R vtagent:vtagent /data /cache
USER vtagent
ENV VTAGENT_BLOB_ROOT=/data/blobs VTAGENT_DATA_DIR=/data/work

EXPOSE 8080
CMD ["python", "main_api.py", "serve", "--host", "0.0.0.0", "--port", "8080"]
