FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY wheels/ /wheels/
COPY requirements.runtime.txt /tmp/requirements.runtime.txt
RUN python -m pip install --no-cache-dir --no-index --find-links=/wheels -r /tmp/requirements.runtime.txt

COPY src ./src
COPY data ./data
COPY models ./models
COPY evidence ./evidence
COPY mlruns ./mlruns
COPY tests ./tests
COPY scripts ./scripts
COPY Makefile requirements.txt requirements.runtime.txt ./
COPY scripts/container_entrypoint.sh /entrypoint.sh

RUN mkdir -p /seed/models /seed/mlruns /app/models /app/mlruns /evidence && cp -a models/. /seed/models/ && cp -a mlruns/. /seed/mlruns/ && chmod +x /entrypoint.sh && cp /app/scripts/container_make.sh /usr/local/bin/make && chmod +x /usr/local/bin/make

VOLUME ["/evidence", "/app/models", "/app/mlruns"]

EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
CMD ["python", "-m", "uvicorn", "src.service:app", "--host", "0.0.0.0", "--port", "8000"]
