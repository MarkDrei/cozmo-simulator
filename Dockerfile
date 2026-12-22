# Cozmo simulator web app, served on port 3000.
# The Cozmo resources are not part of the image: mount a directory that contains them (as downloaded by
# pycozmo_resources download, including the WWise Vorbis codebooks in wwise/) read-only at /pycozmo/assets.
FROM python:3.12-slim

RUN useradd --create-home --uid 1000 cozmo
WORKDIR /app

# pycozmo without its full dependency list (opencv, dpkt are not needed here); same pin as pyproject.toml.
# soundfile bundles libsndfile, which decodes the WWise Vorbis sounds.
ARG PYCOZMO_URL=https://github.com/MarkDrei/pycozmo-fork/archive/4ea26608111bd244b7adb38b4d465ba64cb3ab50.tar.gz
RUN pip install --no-cache-dir numpy "Pillow>=9.1" "flatbuffers>=2.0" soundfile \
    && pip install --no-cache-dir --no-deps "${PYCOZMO_URL}"
COPY LICENSE ./
COPY simulator ./simulator

USER cozmo
ENV PYCOZMO_DIR=/pycozmo HOST=0.0.0.0 PORT=3000 PYTHONUNBUFFERED=1
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3000/healthz')"
CMD ["python", "-m", "simulator.server"]
