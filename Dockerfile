# Cozmo simulator web app, served on port 3000.
# The Cozmo resources are not part of the image: mount a directory that contains them (as downloaded by
# pycozmo_resources.py) read-only at /pycozmo/assets.
FROM python:3.12-slim

RUN useradd --create-home --uid 1000 cozmo
WORKDIR /app

# vgmstream decodes the WWise audio files (https://vgmstream.org), pinned to a release and checksum.
ARG VGMSTREAM_URL=https://github.com/vgmstream/vgmstream/releases/download/r2168/vgmstream-linux.zip
ARG VGMSTREAM_SHA256=e736da315053bf91796d01eca18b54cbcc2d5b328eecdaf15786e7838251f581
RUN python - <<PY
import hashlib, io, os, urllib.request, zipfile
data = urllib.request.urlopen("${VGMSTREAM_URL}", timeout=60).read()
exe = zipfile.ZipFile(io.BytesIO(data)).read("vgmstream-cli")
assert hashlib.sha256(exe).hexdigest() == "${VGMSTREAM_SHA256}", "vgmstream checksum mismatch"
with open("/usr/local/bin/vgmstream-cli", "wb") as f:
    f.write(exe)
os.chmod("/usr/local/bin/vgmstream-cli", 0o755)
PY

# pycozmo without its full dependency list (opencv, dpkt are not needed here); same pin as pyproject.toml.
ARG PYCOZMO_URL=https://github.com/MarkDrei/pycozmo-fork/archive/5713de7e12b5c3df745f85d8267be57550c2a5a4.tar.gz
RUN pip install --no-cache-dir numpy "Pillow>=9.1" "flatbuffers>=2.0" \
    && pip install --no-cache-dir --no-deps "${PYCOZMO_URL}"
COPY LICENSE ./
COPY simulator ./simulator

USER cozmo
ENV PYCOZMO_DIR=/pycozmo HOST=0.0.0.0 PORT=3000 PYTHONUNBUFFERED=1
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3000/healthz')"
CMD ["python", "-m", "simulator.server"]
