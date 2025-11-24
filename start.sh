#!/bin/sh
# Start the API in the background
uvicorn api:app --host 0.0.0.0 --port 8000 &

# Start the Bot
python main.py
