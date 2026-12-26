FROM python:3.11-slim

WORKDIR /app

# Install dependencies cleanly
COPY requirements.txt .
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt

# Copy application, docs, specs, and evaluation suite
COPY . .
RUN chmod +x start.sh

# Expose ADK Web UI port (7860 default / Render injects PORT)
EXPOSE 7860

CMD ["bash", "start.sh"]
