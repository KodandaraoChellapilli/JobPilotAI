FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY jobpilot ./jobpilot
COPY web ./web
ENV APP_ENV=production
EXPOSE 8000
CMD ["uvicorn", "jobpilot.main:app", "--host", "0.0.0.0", "--port", "8000"]
