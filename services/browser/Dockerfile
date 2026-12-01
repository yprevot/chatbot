# Pruebas del widget EN UN NAVEGADOR DE VERDAD (C-b de docs/PENDIENTE.md).
#
# Va aparte del banco de pruebas normal y no comparte imagen: esta pesa ~2 GB
# (Chromium incluido) y el resto de la bateria no tiene por que arrastrarla.
# Perfil "browser" de Compose: se levanta cuando se pide y se va.
FROM mcr.microsoft.com/playwright/python:v1.49.0-noble@sha256:35a390e70ab8ba7fbc909dc01af2329e287e89ccc8fb2f04a1a7ae94cacc5c30

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /tests

COPY requirements.txt .
RUN pip install --no-cache-dir --break-system-packages -r requirements.txt

COPY tests/ ./tests/
COPY pytest.ini .

ENTRYPOINT ["pytest"]
CMD ["-q"]
