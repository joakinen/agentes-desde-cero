# Blender + PrusaSlicer + la API. La misma imagen sirve para "api" y "worker".
# Usa el Blender de Ubuntu (4.0) por sencillez. Para una versión concreta,
# descarga el tarball oficial de download.blender.org y apunta BLENDER a él.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        blender prusa-slicer python3 python3-venv ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /venv
COPY requirements.txt /app/requirements.txt
RUN /venv/bin/pip install --no-cache-dir -r /app/requirements.txt
COPY . /app
WORKDIR /app
# Sin privilegios: Blender abre archivos de terceros.
RUN useradd -m blender && mkdir /datos && chown blender /datos
USER blender
ENV PATH=/venv/bin:$PATH DATOS=/datos
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
