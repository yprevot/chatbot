# Banco de pruebas del stack. Se levanta BAJO DEMANDA (perfil "test"), corre la
# bateria contra los servicios ya en marcha y se va. Ver docs/TESTS.md.
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /tests

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY tests/ ./tests/
COPY pytest.ini .

RUN useradd --create-home --uid 10002 tester
USER tester

# Sin argumentos corre TODO. Con `make test ARGS="-m security"` se filtra.
ENTRYPOINT ["pytest"]
CMD ["-q"]
