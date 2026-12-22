FROM python:3.12-slim
WORKDIR /app
COPY . .
ENV HOST=0.0.0.0
EXPOSE 8765
# Set AGENT_API_KEY in your deployment environment before exposing publicly.
CMD ["python", "app.py", "--host", "0.0.0.0", "--port", "8765"]
