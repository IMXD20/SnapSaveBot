FROM python:alpine
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir pyroblack tgcrypto requests
CMD ["python", "main.py"]