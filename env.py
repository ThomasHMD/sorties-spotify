"""Lecture minimale du `.env` : variables d'environnement d'abord, puis le `.env` du dossier du script
(puis celui du dossier courant). Une valeur vide compte comme absente ; une variable déjà définie n'est jamais écrasée."""
import os
from pathlib import Path

_charge = False


def _analyser(texte):
    out = {}
    for ligne in texte.splitlines():
        t = ligne.strip()
        if not t or t.startswith("#") or "=" not in t:
            continue
        cle, val = t.split("=", 1)
        cle, val = cle.strip(), val.strip()
        if cle.startswith("export "):
            cle = cle[7:].strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        if cle:
            out[cle] = val
    return out


def charger():
    """Lit le `.env` à côté du script (puis dans le dossier courant) et remplit `os.environ`."""
    global _charge
    for dossier in (Path(__file__).resolve().parent, Path.cwd()):
        try:
            lu = _analyser((dossier / ".env").read_text(encoding="utf-8"))
        except OSError:
            continue
        for k, v in lu.items():
            if v and not os.environ.get(k):
                os.environ[k] = v
    _charge = True


def lire(nom, defaut=None):
    """Valeur de `nom` (environnement, puis `.env`), sinon `defaut`."""
    if not os.environ.get(nom) and not _charge:
        charger()
    return os.environ.get(nom) or defaut


def exiger(nom):
    """Comme `lire`, mais lève RuntimeError nommant la clé (jamais sa valeur) si elle est absente ou vide."""
    v = lire(nom)
    if not v:
        raise RuntimeError(f"Variable {nom} absente ou vide (fichier .env à côté du script, ou environnement)")
    return v
