FROM python:3.11-slim

WORKDIR /app

# Install dependencies cleanly
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application, docs, specs, and evaluation suite
COPY . .

# Expose ADK Web UI port (7860 for HF Spaces / configurable via PORT)
EXPOSE 7860

CMD ["./start.sh"]
