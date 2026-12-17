FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini fl_catalog_seed.json ./
ENV PORT=8000
EXPOSE 8000
CMD ["python", "-m", "app.serve"]
