FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY minidb ./minidb
COPY scripts ./scripts

# Les données vivent dans un volume : elles survivent au redémarrage du conteneur.
ENV DATA_DIR=/data
VOLUME /data

EXPOSE 8000

# Un seul worker : le verrou d'écriture (threading.Lock) ne protège qu'un processus.
CMD ["uvicorn", "minidb.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
