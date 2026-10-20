FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY tests ./tests
EXPOSE 8000
# SURAKSHA_WORKERS processes (docker-compose sets 4): they share change signals and the replay clock through
# PostgreSQL (services/live.py) and elect one to run the background loops (services/leader.py).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --timeout-keep-alive 75 --workers ${SURAKSHA_WORKERS:-1}"]
