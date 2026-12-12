FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 STUDIO_DATA_DIR=/data
ARG STUDIO_UID=10001
RUN groupadd --gid "${STUDIO_UID}" studio && useradd --uid "${STUDIO_UID}" --gid studio --no-create-home studio \
    && install -d -o studio -g studio -m 0700 /data \
    && install -d -m 0755 /legacy

WORKDIR /app
COPY pyproject.toml requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY studio ./studio
RUN python -m pip install --no-cache-dir --no-deps .

USER ${STUDIO_UID}:${STUDIO_UID}
EXPOSE 8765
ENTRYPOINT ["studio"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8765"]
