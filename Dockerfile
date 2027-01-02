FROM python:3.11-slim

WORKDIR /app

# Install runtime dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy project files (backend, trained model, mqtt_config.json)
COPY . .

# Hugging Face Spaces routes HTTP health checks to port 7860
ENV PORT=7860
ENV PYTHONUNBUFFERED=1

EXPOSE 7860

CMD ["python", "backend/run_services.py"]
