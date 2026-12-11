FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 STUDIO_DATA_DIR=/data
RUN groupadd --gid 10001 studio && useradd --uid 10001 --gid studio --no-create-home studio \
    && install -d -o studio -g studio -m 0700 /data \
    && install -d -m 0755 /legacy

WORKDIR /app
COPY pyproject.toml requirements.txt ./
COPY studio ./studio
RUN python -m pip install --no-cache-dir .

USER 10001:10001
EXPOSE 8765
ENTRYPOINT ["studio"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8765"]
