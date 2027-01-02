# The Fretly API with the transcription model, for any Linux host (decision 032).
#   docker build -t fretly-backend backend
#   docker run -p 8000:8000 -v fretly-data:/data fretly-backend   # http://localhost:8000/docs
FROM python:3.11-slim-trixie

# FFmpeg converts uploads to WAV and reads their length (pipeline/audio_*.py).
# Debian 13 for its FFmpeg 7.1: 12's 5.1 has known flaws, and 7.1 gives the same tabs (decision 048).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TF_CPP_MIN_LOG_LEVEL=2

WORKDIR /srv/fretly

# Dependencies first, so a code change doesn't reinstall TensorFlow.
COPY requirements-linux.lock .
RUN pip install -r requirements-linux.lock \
    && python -c "import basic_pitch.inference"  # fail the build, not the server, if the model can't import

COPY app app
COPY pipeline pipeline
COPY tab tab

# Run as a normal user, not root. Uploads and the job database go in /data;
# mount a volume there to keep them when the container is replaced.
RUN useradd --create-home --uid 10001 fretly \
    && mkdir /data && chown fretly /data
ENV FRETLY_STORAGE_DIR=/data
VOLUME /data
USER fretly

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
