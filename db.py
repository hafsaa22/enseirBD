"""Base orientée document sur fichier.

Étape 1 : une table = un fichier .jsonl, un document JSON par ligne.
Chaque document a un champ "_id".

Étape 2 : un index sur un champ = un fichier "<table>.<champ>.idx".
Il associe chaque valeur du champ aux positions (offsets en octets) des
documents dans la table. Une lecture via l'index fait seek() directement
sur les bonnes lignes au lieu de parcourir tout le fichier.
"""

import json
import os
import uuid

import stats


# --------------------------------------------------------------------------- #
# CRUD
# --------------------------------------------------------------------------- #
def create(table, doc):
    """Ajoute un document en fin de fichier et renvoie son _id."""
    doc = dict(doc)
    doc.setdefault("_id", uuid.uuid4().hex)
    if _exists(table, doc["_id"]):
        raise ValueError(f"_id déjà présent : {doc['_id']}")

    offset = os.path.getsize(table) if os.path.exists(table) else 0
    with open(table, "ab") as f:
        f.write((json.dumps(doc, ensure_ascii=False) + "\n").encode("utf-8"))

    # Les écritures tiennent les index à jour.
    for field in index_fields(table):
        if field in doc:
            index = _load_index(table, field)
            index.setdefault(_key(doc[field]), []).append(offset)
            _save_index(table, field, index)
    return doc["_id"]


def read(table, _id):
    """Renvoie le document de ce _id, ou None (via l'index _id s'il existe)."""
    if "_id" in index_fields(table):
        docs = find(table, "_id", _id)
        return docs[0] if docs else None

    stats.reset()
    if not os.path.exists(table):
        return None
    with open(table, "rb") as f:
        for line in f:
            stats.count(line)
            doc = json.loads(line)
            if doc["_id"] == _id:
                return doc
    return None


def find(table, field, value):
    """Renvoie tous les documents où doc[field] == value.

    Avec un index sur `field` : on ne lit que les lignes concernées.
    Sans index : on parcourt tout le fichier.
    """
    stats.reset()
    if not os.path.exists(table):
        return []

    if field in index_fields(table):
        offsets = _load_index(table, field).get(_key(value), [])
        docs = []
        with open(table, "rb") as f:
            for offset in offsets:
                f.seek(offset)
                line = f.readline()
                stats.count(line)
                docs.append(json.loads(line))
        return docs

    docs = []
    with open(table, "rb") as f:
        for line in f:
            stats.count(line)
            doc = json.loads(line)
            if field in doc and doc[field] == value:
                docs.append(doc)
    return docs


def update(table, _id, changes):
    """Modifie les champs donnés d'un document. Renvoie True si trouvé."""
    return _rewrite(table, _id, lambda doc: {**doc, **changes, "_id": _id})


def delete(table, _id):
    """Supprime un document. Renvoie True si trouvé."""
    return _rewrite(table, _id, lambda _: None)


def _rewrite(table, _id, change):
    """Réécrit le fichier en appliquant `change` au document visé.

    `change` renvoie le nouveau document, ou None pour le supprimer.
    Les offsets des lignes suivantes changent : on reconstruit les index.
    """
    if not os.path.exists(table):
        return False
    found = False
    tmp = table + ".tmp"
    with open(table, "rb") as src, open(tmp, "wb") as dst:
        for line in src:
            doc = json.loads(line)
            if doc["_id"] == _id:
                found = True
                doc = change(doc)
                if doc is None:
                    continue
                line = (json.dumps(doc, ensure_ascii=False) + "\n").encode("utf-8")
            dst.write(line)
    os.replace(tmp, table)
    if found:
        rebuild_indexes(table)
    return found


def _exists(table, _id):
    """Vrai si un document avec ce _id est déjà dans la table."""
    if not os.path.exists(table):
        return False
    if "_id" in index_fields(table):
        return _key(_id) in _load_index(table, "_id")
    with open(table, "rb") as f:
        return any(json.loads(line)["_id"] == _id for line in f)


# --------------------------------------------------------------------------- #
# Index
# --------------------------------------------------------------------------- #
def create_index(table, field):
    """Crée (ou recrée) l'index de `field` : {valeur: [offsets]} sur le disque."""
    index = {}
    if os.path.exists(table):
        with open(table, "rb") as f:
            while True:
                offset = f.tell()
                line = f.readline()
                if not line:
                    break
                doc = json.loads(line)
                if field in doc:
                    index.setdefault(_key(doc[field]), []).append(offset)
    _save_index(table, field, index)


def drop_index(table, field):
    """Supprime l'index de `field`."""
    path = _index_path(table, field)
    if os.path.exists(path):
        os.remove(path)


def index_fields(table):
    """Liste des champs indexés de la table (d'après les fichiers .idx)."""
    folder = os.path.dirname(table) or "."
    prefix = os.path.basename(table) + "."
    if not os.path.isdir(folder):
        return []
    return [
        name[len(prefix):-len(".idx")]
        for name in os.listdir(folder)
        if name.startswith(prefix) and name.endswith(".idx")
    ]


def rebuild_indexes(table):
    """Reconstruit tous les index de la table (après une réécriture du fichier)."""
    for field in index_fields(table):
        create_index(table, field)


def _index_path(table, field):
    return f"{table}.{field}.idx"


def _key(value):
    """Clé JSON d'une valeur : distingue 1 et "1"."""
    return json.dumps(value, ensure_ascii=False)


def _load_index(table, field):
    with open(_index_path(table, field), "rb") as f:
        data = f.read()
    stats.count_index(data)
    return json.loads(data)


def _save_index(table, field, index):
    path = _index_path(table, field)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False)
    os.replace(path + ".tmp", path)
