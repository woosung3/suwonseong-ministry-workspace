FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_HOST=0.0.0.0 \
    APP_PORT=10000 \
    ROSTER_MODE=suwonseong_youth \
    TZ=Asia/Seoul
COPY app ./app
COPY db ./db
COPY run.sh ./run.sh
RUN mkdir -p /app/data/uploads /app/backups
EXPOSE 10000
CMD ["python3", "app/server.py"]
