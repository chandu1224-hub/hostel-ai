FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# FreeType/Harfbuzz/Fribidi support Tamil shaping in Pillow cards.
RUN apt-get update && apt-get install -y --no-install-recommends libfreetype6 libharfbuzz0b libfribidi0 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Cloud hosts override this; Hugging Face Spaces expects 7860.
ENV PORT=7860
EXPOSE 7860

CMD ["python", "-u", "bot.py"]
