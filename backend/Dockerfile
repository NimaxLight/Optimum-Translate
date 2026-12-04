FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py dispatcher.py credentials.py transport.py deepl.py dictionaries.py mozhi.py opus.py local_http.py heavy.py ./
COPY web/ ./web/
USER 10001:10001
CMD ["python", "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8100", "--workers", "1", "--no-access-log", "--limit-concurrency", "16", "--no-proxy-headers"]
