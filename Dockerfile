FROM FROM python:3.11
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir pyroblack tgcrypto requests
CMD ["python", "main.py"]