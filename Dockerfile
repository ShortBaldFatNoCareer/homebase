FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY homebase ./homebase
RUN useradd --uid 1000 app && mkdir -p /app/data && chown app /app/data
USER app
ENV DB_PATH=/app/data/homebase.db PYTHONUNBUFFERED=1
CMD ["python", "-m", "homebase"]
