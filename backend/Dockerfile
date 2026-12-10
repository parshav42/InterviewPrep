FROM python:3.12-slim
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr-eng espeak-ng ffmpeg \
    && rm -rf /var/lib/apt/lists/*
ENV TESSDATA_PREFIX=/usr/share/tesseract-ocr/5/tessdata
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app app
COPY backend/migrations migrations
COPY backend/alembic.ini .
COPY index.html admin.html admin.js favicon.svg ./
COPY css css
COPY native_info native_info
COPY backend/scripts scripts
ENV VOSK_MODEL_DIR=/opt/voice/vosk-model-small-en-us-0.15
ENV VOSK_HINDI_MODEL_DIR=/opt/voice/vosk-model-small-hi-0.22
RUN python scripts/install_voice_model.py /opt/voice \
    && python scripts/install_voice_model.py /opt/voice --language hi
COPY backend/start.sh .
COPY js js
CMD ["sh", "start.sh"]
