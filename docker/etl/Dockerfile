FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    default-mysql-client \
    netcat-openbsd \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY etl/ /app/etl/
COPY data_lake/ /app/data_lake/
# COPY docker/mysql-init/ /app/docker/mysql-init/
COPY dashboard/ /app/dashboard/


RUN mkdir -p /app/logs /app/staging
EXPOSE 8501


CMD ["python", "etl/etl_pipeline.py"]