FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
# One build layer keeps VFS installations lightweight. The build context is read-only.
RUN --mount=type=bind,target=/src --mount=type=secret,id=build_ca \
    set -eu; \
    if [ -f /run/secrets/build_ca ]; then export PIP_CERT=/run/secrets/build_ca; fi; \
    apt-get update; apt-get install -y --no-install-recommends espeak-ng; \
    rm -rf /var/lib/apt/lists/*; \
    pip install --disable-pip-version-check --no-cache-dir -r /src/requirements.txt; \
    useradd --uid 11021 --create-home travel; \
    cp -R /src/*.py /src/index.html /src/public /src/licenses /src/requirements.txt /app/; \
    chmod -R a+rX /app; \
    mkdir /app/data /app/backups; \
    chown travel:travel /app/data /app/backups
USER travel
EXPOSE 8312
HEALTHCHECK --interval=30s --timeout=4s --start-period=4s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8312/health',timeout=3)"
CMD ["python","-m","uvicorn","server:app","--host","0.0.0.0","--port","8312","--no-access-log"]
