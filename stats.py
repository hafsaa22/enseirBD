"""Compteur de ce que la base lit sur le disque.

Sert de point de comparaison entre les étapes (sans index, avec index, partitions).
"""

lines_read = 0
bytes_read = 0


def reset():
    """Remet les compteurs à zéro avant une mesure."""
    global lines_read, bytes_read
    lines_read = 0
    bytes_read = 0


def count(line):
    """Compte une ligne lue dans un fichier (line est en bytes)."""
    global lines_read, bytes_read
    lines_read += 1
    bytes_read += len(line)


def report():
    """Renvoie les compteurs actuels."""
    return {"lines_read": lines_read, "bytes_read": bytes_read}
