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

# Container health reports backend readiness; start.sh supervises all three processes.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)" || exit 1
