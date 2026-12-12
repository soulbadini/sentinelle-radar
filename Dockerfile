FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && python -m patchright install --with-deps chromium \
 && python -m playwright install chromium
COPY . .
EXPOSE 8502
CMD ["streamlit", "run", "app/app.py", "--server.address=0.0.0.0", "--server.port=8502", "--server.headless=true"]
