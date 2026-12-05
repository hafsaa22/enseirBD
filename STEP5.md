# Étape 5 — réplication

Lancer trois instances, chacune avec son propre volume :

```bash
docker compose up --build -d
```

Les API sont disponibles sur `localhost:8001`, `localhost:8002` et
`localhost:8003`. Exemple de démonstration :

```bash
curl -X POST http://localhost:8001/posts/docs \
  -H 'Content-Type: application/json' \
  -d '{"_id": 1, "Title": "exemple"}'
curl http://localhost:8002/posts/docs/1
curl http://localhost:8003/posts/docs/1

docker compose stop node3
curl -X POST http://localhost:8001/posts/docs \
  -H 'Content-Type: application/json' \
  -d '{"_id": 2, "Title": "pendant la panne"}'
docker compose start node3
curl http://localhost:8003/posts/docs/2
```

Chaque écriture API est enregistrée dans le journal local, appliquée à la table
puis envoyée aux autres instances. Une instance revenue en ligne récupère les
opérations manquées auprès des autres toutes les deux secondes. Un succès HTTP
pour une écriture dans ce cluster signifie qu'au moins une autre instance l'a
confirmée. Si aucune autre instance ne répond, l'API renvoie `503` ; l'écriture
reste enregistrée localement et sera synchronisée quand un pair reviendra.

Cette étape réplique les écritures effectuées par l'API. Pour une démonstration
avec les données Stack Exchange, importer le jeu initial sur chaque volume avant
de lancer des écritures API :

```bash
for node in node1 node2 node3; do
  docker compose cp data/movies-stackexchange/Posts.xml "$node":/tmp/Posts.xml
  docker compose exec "$node" python load_data.py /tmp/Posts.xml
done
```

Le sharding entre instances est le bonus de l'énoncé et n'est pas implémenté ici.
