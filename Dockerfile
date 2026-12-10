FROM python:3.11-slim
WORKDIR /tap
COPY src src
COPY tests tests
COPY examples examples
ENV PYTHONPATH=/tap/src PYTHONDONTWRITEBYTECODE=1
CMD ["python3", "-m", "spantap", "--state", "/state", "serve", "--host", "0.0.0.0"]
