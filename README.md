# enseirBD — TP DataOps

Projet de Hafsa Hounaoui et Sohayb El Yaktini.

Base NoSQL orientée document réalisée avec des fichiers JSON Lines et la
bibliothèque standard Python pour le stockage, les index, le partitionnement et
le journal. Le paquet Python garde le nom interne `minidb`. FastAPI et httpx
servent uniquement aux échanges HTTP. Le projet
utilise les données Stack Exchange du TP pour mesurer les lectures.

## Fonctionnalités et architecture

| Composant | Rôle |
| --- | --- |
| `minidb/api.py` | Routes REST, conversion des paramètres et codes HTTP |
| `minidb/service.py` | Verrou d'écriture, ordre des événements, rejeu et échanges entre réplicas |
| `minidb/storage.py` | CRUD JSONL et choix des fichiers à lire |
| `minidb/indexes.py` | Index persistants `{valeur JSON: [offsets]}` |
| `minidb/partitions.py` | Hachage de `_id`, manifeste et publication des partitions |
| `minidb/replication.py` | Journal local et synchronisation HTTP |
| `minidb/metrics.py` | Compteurs de lignes et d'octets lus |

Une table `posts` est stockée dans `DATA_DIR/posts.jsonl`. Chaque document a
un `_id` entier ou chaîne. Les deux types sont distincts. Un index de champ
produit un fichier `.idx` ; les partitions, si elles existent, sont des fichiers
JSONL distincts désignés par un manifeste `.partitions.json`.

## Installation et exécution locale

Prérequis : Python 3.12, Docker pour les conteneurs, et `kubectl` avec un cluster
pour Kubernetes. Les dépendances directes sont figées dans `requirements.txt`.

```bash
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
uvicorn minidb.api:app --host 127.0.0.1 --port 8000 --workers 1
```

Par défaut, les données vont dans `data/`. Pour un répertoire isolé :
`DATA_DIR=/tmp/minidb-demo uvicorn minidb.api:app --port 8000 --workers 1`.

## Données, tests et mesures

Importer `Posts.xml` sans écritures API simultanées :

```bash
python -m scripts.import_posts data/movies-stackexchange/Posts.xml
python -m pytest -q
python -m benchmarks.compare --table data/posts.jsonl
```

Le benchmark copie la table dans un répertoire temporaire : il ne modifie pas
les données Stack Exchange. Il compare le balayage, l'index `_id` et huit
partitions pour `_id`, puis une recherche sur `PostTypeId` qui traverse toutes
les partitions. Les temps dépendent de la machine ; lignes et octets lus
décrivent le travail du moteur. Pour partitionner une table locale, appeler
`partitions.partition_table(table, count=8)` depuis Python. Une reconstruction
avec `replace=True` lit les partitions actives ; les anciens fichiers sont
conservés pour permettre la reprise.

## API

```bash
curl -X POST http://localhost:8000/posts/docs -H 'Content-Type: application/json' \
  -d '{"_id": 42, "Title": "exemple"}'
curl http://localhost:8000/posts/docs/42
curl -X PATCH http://localhost:8000/posts/docs/42 -H 'Content-Type: application/json' \
  -d '{"Title": "modifié"}'
curl -X POST http://localhost:8000/posts/indexes/Title
curl 'http://localhost:8000/posts/find?field=Title&value=modifi%C3%A9'
curl -X DELETE http://localhost:8000/posts/docs/42
```

`/docs/42` désigne l'entier `42` ; pour la chaîne `"42"`, ajouter
`?id_type=string` aux routes GET, PATCH et DELETE. `/find` accepte
`value_type=string` pour une chaîne littérale ou `value_type=json` pour un
nombre, un booléen, `null`, une liste ou un objet JSON. Sans indication, une
valeur numérique est traitée comme un entier. Les
recherches indexées et non indexées appliquent la même égalité JSON stricte.

## Docker Compose

```bash
docker compose up --build -d
docker compose ps
docker compose stop node3
docker compose start node3
```

Les API sont sur les ports 8001, 8002 et 8003. Chaque instance a son propre
volume. `node1` est l'unique écrivain client ; les deux autres servent les
lectures et la réplication. Une écriture client sur un secondaire renvoie `503`.
En cluster, `NODE_NAME` et `WRITE_NODE` sont obligatoires ; sans `PEERS`,
l'instance fonctionne seule et accepte les écritures.
La démonstration complète est dans [DEMO.md](DEMO.md).

## Kubernetes

Le manifeste `k8s/minidb.yaml` crée un StatefulSet de trois pods, un PVC par
pod, un service headless pour la réplication et un service client qui cible
`minidb-0`, l'écrivain. La contrainte de répartition favorise plusieurs nœuds ;
elle ne peut pas garantir leur disponibilité. Pour un cluster **kind**, utiliser
un tag inédit afin d'éviter une ancienne image mise en cache :

```bash
TAG=minidb:demo-$(date +%s)
docker build -t "$TAG" .
kind load docker-image "$TAG" --name kind
sed "s#image: minidb:latest#image: $TAG#" k8s/minidb.yaml | kubectl apply -f -
kubectl rollout status statefulset/minidb -n minidb
kubectl get pods,pvc -n minidb -o wide
kubectl port-forward -n minidb svc/minidb 8000:8000
```

Sur un autre cluster, publier l'image dans un registre accessible aux nœuds et
mettre son tag dans le manifeste. La CI GitHub Actions lance les tests et
construit l'image ; elle ne publie ni ne déploie automatiquement.

## Garanties et limites

Les écritures API sont journalisées avant application. Le moteur synchronise
ensuite la table, les index et le marqueur d'application ; au démarrage, il
reconstruit les index et rejoue les événements non marqués. Les événements du
mode mono-écrivain sont numérotés et appliqués dans l'ordre sur chaque pair.
Une réponse de succès à une écriture dans le cluster signifie qu'au moins un
autre réplica l'a confirmée. Un `503` peut suivre une écriture déjà durable
localement : relire avant de retenter. Les lectures des secondaires peuvent
être temporairement en retard.

Les index sont entièrement reconstructibles depuis les fichiers JSONL. Au
démarrage de l'API, les index existants sont reconstruits avant le rejeu du
journal. Pour utiliser directement le moteur sur une ancienne table, appeler
`storage.rebuild_indexes(table)` une fois si ses index proviennent d'une
ancienne version.

Il n'y a pas de bascule automatique de l'écrivain, de transaction distribuée
ni de sharding. Les imports directs
ne sont pas répliqués ; les routes internes supposent un réseau de confiance.
Les opérations d'import et de repartitionnement sont à effectuer hors des
écritures API. Un seul worker Uvicorn doit accéder à chaque volume.
