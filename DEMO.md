# enseirBD — soutenance de 10 à 15 minutes

Préparer avant la séance : dépendances Python installées, données
`data/posts.jsonl` présentes, Docker disponible. Garder deux terminaux.

| Temps | Démonstration | Message à expliquer |
| --- | --- | --- |
| 0–2 min | Montrer `minidb/` et le format JSONL | `enseirBD` est le projet ; `minidb` est son paquet Python. Toute la logique de base utilise des fichiers. |
| 2–4 min | `python -m pytest -q` | CRUD, index, partitionnement, reprise et réplication sont testés. |
| 4–6 min | `python -m benchmarks.compare --table data/posts.jsonl` | `_id` bénéficie de l'index ou du routage ; un autre champ balaie les partitions. |
| 6–10 min | Séquence Compose ci-dessous | Trois volumes, un écrivain, réplication et rattrapage. |
| 10–12 min | `kubectl get pods,pvc -n minidb -o wide` | Montrer les PVC et les nœuds ; ne pas promettre un nœud par pod. |
| 12–15 min | Questions | Expliquer l'écrivain unique, le `503` ambigu, le retard possible des secondaires et l'absence de bascule automatique. |

Séquence Compose, sur des volumes de démonstration ne contenant pas les données
Stack Exchange. Utiliser un projet dédié pour ne pas toucher à un autre cluster
Compose :

```bash
docker compose -p minidb-demo up --build -d
curl -X POST localhost:8001/demo/docs -H 'Content-Type: application/json' \
  -d '{"_id": 901, "Title": "avant la panne"}'
curl localhost:8002/demo/docs/901
docker compose -p minidb-demo stop node3
curl -X POST localhost:8001/demo/docs -H 'Content-Type: application/json' \
  -d '{"_id": 902, "Title": "pendant la panne"}'
docker compose -p minidb-demo start node3
curl localhost:8003/demo/docs/902
docker compose -p minidb-demo down -v
```

Attendre quelques secondes après `start` si le rattrapage n'est pas encore
visible. La commande finale ne supprime que les volumes du projet `minidb-demo`.
Pour une démonstration Kubernetes, construire et charger l'image avec un tag
inédit selon le README, puis lancer :

```bash
kubectl get pods,pvc -n minidb -o wide
kubectl scale statefulset/minidb -n minidb --replicas=2
# Écrire via le service client pendant l'absence de minidb-2.
kubectl scale statefulset/minidb -n minidb --replicas=3
kubectl rollout status statefulset/minidb -n minidb
```

Cette réduction est à faire uniquement sur un namespace de démonstration, ou
si ses données peuvent être utilisées pour la présentation.
