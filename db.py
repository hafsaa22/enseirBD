"""Étape 1 : base orientée document sur fichier.

Une table = un fichier .jsonl, un document JSON par ligne.
Chaque document a un champ "_id".
"""

import json
import os
import uuid

import stats


def create(table, doc):
    """Ajoute un document en fin de fichier et renvoie son _id."""
    doc = dict(doc)
    doc.setdefault("_id", uuid.uuid4().hex)
    if os.path.exists(table):
        with open(table, encoding="utf-8") as f:
            for line in f:
                if json.loads(line)["_id"] == doc["_id"]:
                    raise ValueError(f"_id déjà présent : {doc['_id']}")
    with open(table, "a", encoding="utf-8") as f:
        f.write(json.dumps(doc, ensure_ascii=False) + "\n")
    return doc["_id"]


def read(table, _id):
    """Parcourt le fichier et renvoie le document, ou None."""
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


def update(table, _id, changes):
    """Modifie les champs donnés d'un document. Renvoie True si trouvé."""
    return _rewrite(table, _id, lambda doc: {**doc, **changes, "_id": _id})


def delete(table, _id):
    """Supprime un document. Renvoie True si trouvé."""
    return _rewrite(table, _id, lambda _: None)


def _rewrite(table, _id, change):
    """Réécrit le fichier en appliquant `change` au document visé.

    `change` renvoie le nouveau document, ou None pour le supprimer.
    """
    if not os.path.exists(table):
        return False
    found = False
    tmp = table + ".tmp"
    with open(table, encoding="utf-8") as src, open(tmp, "w", encoding="utf-8") as dst:
        for line in src:
            doc = json.loads(line)
            if doc["_id"] == _id:
                found = True
                doc = change(doc)
                if doc is None:
                    continue
            dst.write(json.dumps(doc, ensure_ascii=False) + "\n")
    os.replace(tmp, table)
    return found
