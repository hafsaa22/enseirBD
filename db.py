"""Base orientée document sur fichier.

Étape 1 : une table = un fichier .jsonl, un document JSON par ligne.
Chaque document a un champ "_id".

Étape 2 : un index sur un champ = un fichier "<table>.<champ>.idx".
Il associe chaque valeur du champ aux positions (offsets en octets) des
documents dans la table. Une lecture via l'index fait seek() directement
sur les bonnes lignes au lieu de parcourir tout le fichier.

Étape 3 : la table peut être répartie dans plusieurs fichiers par hachage
stable de _id. Les recherches sur _id ciblent une seule partition.
"""

import hashlib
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
    info = partition_info(table)
    if info:
        return create(_partition_path(table, doc["_id"], info), doc)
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
    info = partition_info(table)
    if info:
        return read(_partition_path(table, _id, info), _id)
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


def find(table, field, value, _reset=True, use_index=True):
    """Renvoie tous les documents où doc[field] == value.

    Avec un index sur `field` : on ne lit que les lignes concernées.
    Sans index : on parcourt tout le fichier.
    """
    if _reset:
        stats.reset()
    info = partition_info(table)
    if info:
        paths = (
            [_partition_path(table, value, info)] if field == info["key"]
            else [_partition_file(table, i) for i in range(info["count"])]
        )
        return [
            doc for path in paths
            for doc in find(path, field, value, _reset=False, use_index=use_index)
        ]
    if not os.path.exists(table):
        return []

    if use_index and field in index_fields(table):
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
    info = partition_info(table)
    if info:
        return update(_partition_path(table, _id, info), _id, changes)
    return _rewrite(table, _id, lambda doc: {**doc, **changes, "_id": _id})


def delete(table, _id):
    """Supprime un document. Renvoie True si trouvé."""
    info = partition_info(table)
    if info:
        return delete(_partition_path(table, _id, info), _id)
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
    info = partition_info(table)
    if info:
        for i in range(info["count"]):
            create_index(_partition_file(table, i), field)
        return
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
    info = partition_info(table)
    if info:
        for i in range(info["count"]):
            drop_index(_partition_file(table, i), field)
        return
    path = _index_path(table, field)
    if os.path.exists(path):
        os.remove(path)


def index_fields(table):
    """Liste des champs indexés de la table (d'après les fichiers .idx)."""
    info = partition_info(table)
    if info:
        return index_fields(_partition_file(table, 0))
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


# --------------------------------------------------------------------------- #
# Partitionnement (étape 3)
# --------------------------------------------------------------------------- #
def partition_info(table):
    """Configuration de la table partitionnée, ou None."""
    path = table + ".partitions.json"
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _partition_file(table, number):
    return f"{table}.part-{number:02d}.jsonl"


def _partition_path(table, value, info):
    number = _partition_number(value, info["count"])
    return _partition_file(table, number)


def _partition_number(value, count):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return int.from_bytes(hashlib.sha256(encoded).digest()[:8], "big") % count


def partition_table(table, count=8, replace=False):
    """Répartit la table existante par hachage de _id dans `count` fichiers.

    Le fichier d'origine reste comme photographie pour la comparaison des mesures.
    `replace=True` reconstruit les partitions depuis le fichier d'origine après
    un nouvel import. Sans cette option, une seconde partition serait dangereuse
    car le fichier d'origine ne reçoit plus les écritures CRUD.
    """
    if count < 2:
        raise ValueError("Il faut au moins deux partitions")
    if not os.path.exists(table):
        raise FileNotFoundError(table)
    previous = partition_info(table)
    if previous and not replace:
        raise ValueError("Table déjà partitionnée ; utiliser replace=True après un nouvel import")
    fields = index_fields(table)
    info = {"key": "_id", "count": count}
    paths = [_partition_file(table, i) for i in range(count)]
    outputs = [open(path + ".tmp", "wb") for path in paths]
    try:
        with open(table, "rb") as source:
            for line in source:
                doc = json.loads(line)
                number = _partition_number(doc["_id"], count)
                outputs[number].write(line)
    finally:
        for output in outputs:
            output.close()
    for path in paths:
        os.replace(path + ".tmp", path)
    if previous:
        for i in range(previous["count"]):
            old_path = _partition_file(table, i)
            if old_path not in paths:
                for field in index_fields(old_path):
                    drop_index(old_path, field)
                os.remove(old_path)
    manifest = table + ".partitions.json"
    with open(manifest + ".tmp", "w", encoding="utf-8") as f:
        json.dump(info, f)
    os.replace(manifest + ".tmp", manifest)
    for field in fields:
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
