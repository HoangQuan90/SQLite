# Home Assistant Supervisor 2026.04+ no longer injects BUILD_FROM by default.
# Use an explicit multi-architecture base image instead.
FROM python:3.12-alpine

WORKDIR /app

COPY print-learn-server.py /app/print-learn-server.py
COPY run.sh /run.sh

RUN chmod 0755 /run.sh

ENV PRINT_DB_PATH=/data/print_learn.db \
    PRINT_BOT_PORT=8765

CMD ["/run.sh"]
