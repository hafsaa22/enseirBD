# DataOps tp project

NoSQL database
document-oriented

## Technos

- **Python 3.12** : langage du projet, toute la logique de la base est écrite à la main.
- **JSON Lines (`.jsonl`)** : format de stockage, un document JSON par ligne.
- **json** : bibliothèque standard pour lire et écrire les documents.
- **pathlib / open()** : gestion des fichiers sur le disque (tables, index, partitions).
- **dict + seek() / tell()** : index fait maison qui associe une valeur à la position du document dans le fichier.
- **hashlib** : répartition des documents dans les partitions par hachage de la clé.
- **FastAPI** : API REST qui expose les opérations CRUD.
- **Uvicorn** : serveur HTTP qui fait tourner l'API.
- **requests** : client HTTP pour que les instances communiquent entre elles (réplication).
- **threading.Lock** : protège les écritures concurrentes sur les fichiers.
- **pytest** : tests unitaires et d'intégration.
- **time.perf_counter()** : mesure des performances (avec et sans index ou partitions).
- **Docker** : image de la base, avec des données persistantes.
- **Kubernetes** : déploiement de plusieurs instances sur plusieurs nœuds.
- **GitHub Actions** (bonus) : CI/CD qui lance les tests et construit l'image Docker.

prod by: HOUNAOUI Hafsa && EL YAKTINI Sohayb
