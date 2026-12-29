FROM python:3.12-slim
WORKDIR /shop
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY api.py index.html ./
USER 10001
CMD ["python","api.py"]
