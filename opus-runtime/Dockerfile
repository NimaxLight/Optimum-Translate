FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    OMP_NUM_THREADS=2

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir --only-binary=:all: \
    ctranslate2==4.8.3 \
    sentencepiece==0.2.1

WORKDIR /work

ENTRYPOINT ["python"]
