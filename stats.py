"""Compteur de ce que la base lit sur le disque.

Sert de point de comparaison entre les étapes (sans index, avec index, partitions).
"""

lines_read = 0
bytes_read = 0
index_bytes_read = 0


def reset():
    """Remet les compteurs à zéro avant une mesure."""
    global lines_read, bytes_read, index_bytes_read
    lines_read = 0
    bytes_read = 0
    index_bytes_read = 0


def count(line):
    """Compte une ligne lue dans une table (line est en bytes)."""
    global lines_read, bytes_read
    lines_read += 1
    bytes_read += len(line)


def count_index(data):
    """Compte les octets lus dans un fichier d'index."""
    global index_bytes_read
    index_bytes_read += len(data)


def report():
    """Renvoie les compteurs actuels."""
    return {
        "lines_read": lines_read,
        "bytes_read": bytes_read,
        "index_bytes_read": index_bytes_read,
    }
