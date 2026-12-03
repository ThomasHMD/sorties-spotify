#!/usr/bin/env python3
"""sorties.py : tient à jour une playlist Spotify « Sorties (6 mois) » avec les nouvelles sorties de tes artistes.

Chaque passage (prévu une fois par semaine) :
  - ajoute les sorties des 183 derniers jours (6 mois) qui ne sont pas encore dans la playlist, chacune à sa place selon
    sa date de sortie (la plus récente en haut) ;
  - retire les albums sortis il y a plus de 6 mois ;
  - range la playlist à la fin (avec --ecrire) : date de sortie décroissante, un seul exemplaire de chaque titre.

Artistes : suivis sur Spotify, artistes des albums enregistrés, artistes dont les titres aimés pèsent assez, et (facultatif)
le top 200 d'un profil stats.fm. Un titre aimé pèse la moitié d'un titre aimé aujourd'hui tous les 2 ans, le double s'il fait
partie d'un album dont tu as aimé au moins 2 titres dans les 2 ans de sa sortie ; un artiste entre par ses titres aimés quand la
somme des poids atteint 2. Un artiste du top stats.fm sans aucun stream sur les 24 derniers mois sort de la liste (sauf s'il est
suivi et qu'un de ses titres est aimé) : le top se recomplète avec les suivants. Poids et streams sont calculés une fois et
gardés dans .cache/sorties/poids-artistes.json (recalcul au bout de 28 jours ou quand tes titres aimés changent). Pour la plupart : albums seulement, ni rééditions, ni lives, ni compilations, ni BO, ni
musique pour enfants, ni artistes exclus. Pour les 100 premiers du top stats.fm (réglable), s'ajoutent leurs singles,
leurs EP et leurs featurings (y compris le seul titre d'un feat sur l'album d'un autre artiste), rapprochés de Spotify
par ISRC et protégés des homonymes par l'identifiant Spotify de l'artiste. Les prises d'archives (take N, work tape,
demo, outtake) sont écartées. Les dates de Spotify et de Deezer peuvent différer de 35 jours au plus.

Sources : Spotify pour tes listes (en cache sur disque) et pour l'écriture ; **Deezer** pour les discographies.
La route Spotify `/artists/{id}/albums` a un plafond journalier très bas en development mode (429 avec Retry-After
de 24 h après moins de 100 appels) : ce script ne l'appelle jamais.

Artistes disparus et groupes séparés : une sortie est écartée (« archives (artiste disparu le AAAA-MM-JJ) » ou « archives
(groupe séparé en AAAA) ») quand l'artiste a une fin de vie connue sur MusicBrainz plus de 12 mois avant la date de sortie
(les rééditions d'archives passent sinon, leurs titres ayant un ISRC récent). Moins de 12 mois : sortie posthume, gardée.
Fin inconnue, artiste absent de MusicBrainz ou service en panne : jamais bloquant. Un groupe reformé que MusicBrainz porte
encore comme séparé : une ligne dans sorties-reformes.txt. Cache : .cache/sorties/musicbrainz.json (vivants revérifiés
tous les 90 jours).

Ce que tu ajoutes ou retires à la main est respecté. Chaque sortie vue (ajoutée, écartée ou déjà présente) est notée dans
l'état, sauvé après chaque ajout : une sortie retirée à la main ne revient jamais.

Usage : python3 sorties.py                        # essai à blanc : liste ce qui serait ajouté, écarté, rangé
        python3 sorties.py --ecrire               # ajoute, retire et range pour de vrai
        python3 sorties.py --ranger --ecrire      # range seulement la playlist (sans --ecrire : essai à blanc)
        python3 sorties.py --ranger --archives    # retire aussi de la playlist les titres d'artistes disparus (avec --ecrire : pour de vrai)
        python3 sorties.py --ranger --poids       # retire les albums ajoutés par le script dont l'artiste n'est plus dans la liste (avec --ecrire : pour de vrai)
        python3 sorties.py --depuis AAAA-MM-JJ    # autre début de fenêtre (par défaut : 183 jours)
Réglages (variables d'environnement, `.env` à côté du script, ou arguments : voir --help) :
SORTIES_PLAYLIST, SORTIES_EXCLUSION_PLAYLIST, STATSFM_USER, STATSFM_TOP_PRIORITE, DEPUIS.
Écarter un artiste pour toujours : une ligne dans sorties-exclusions.txt (modèle : sorties-exclusions.exemple.txt).
Garder un groupe reformé : une ligne dans sorties-reformes.txt (modèle : sorties-reformes.exemple.txt).
"""
import argparse
import datetime
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import hashlib
from collections import Counter, defaultdict
from pathlib import Path

import env

import spotify as sp  # noqa: E402

HERE = Path(__file__).resolve().parent
def _arguments():
    p = argparse.ArgumentParser(
        description="Tient à jour une playlist Spotify avec les nouvelles sorties de tes artistes (essai à blanc sans --ecrire).")
    p.add_argument("--playlist", default=env.lire("SORTIES_PLAYLIST"), metavar="ID_OU_LIEN",
                   help="la playlist à tenir à jour, créée à l'avance (env : SORTIES_PLAYLIST)")
    p.add_argument("--exclusion", default=env.lire("SORTIES_EXCLUSION_PLAYLIST"), metavar="ID_OU_LIEN",
                   help="facultatif : une playlist dont les artistes sont toujours exclus (env : SORTIES_EXCLUSION_PLAYLIST)")
    p.add_argument("--statsfm", default=env.lire("STATSFM_USER"), metavar="PSEUDO",
                   help="facultatif : pseudo stats.fm (profil public) dont le top 200 s'ajoute aux artistes (env : STATSFM_USER)")
    p.add_argument("--top", type=int, default=int(env.lire("STATSFM_TOP_PRIORITE", "100")), metavar="N",
                   help="les N premiers artistes du top stats.fm ont aussi leurs singles, EP et feats, 0 à 200 (env : STATSFM_TOP_PRIORITE, défaut 100)")
    p.add_argument("--depuis", default=env.lire("DEPUIS"), metavar="AAAA-MM-JJ",
                   help="début de la fenêtre (env : DEPUIS ; défaut : les 183 derniers jours)")
    p.add_argument("--ranger", action="store_true",
                   help="range seulement la playlist (date décroissante, titres uniques) sans chercher de sorties")
    p.add_argument("--archives", action="store_true",
                   help="avec --ranger : retire aussi les titres d'artistes disparus ou de groupes séparés (MusicBrainz)")
    p.add_argument("--poids", action="store_true",
                   help="avec --ranger : retire les sorties ajoutées par le script dont l'artiste n'est plus dans la liste (titres aimés pondérés, top en sommeil)")
    p.add_argument("--ecrire", action="store_true", help="ajoute, retire et range pour de vrai (sinon : essai à blanc)")
    a = p.parse_args()
    for nom in ("playlist", "exclusion"):
        v = getattr(a, nom)
        if v:
            m = re.search(r"(?<![A-Za-z0-9])[A-Za-z0-9]{22}(?![A-Za-z0-9])", v)
            if not m:
                p.error(f"--{nom} : identifiant de playlist Spotify non reconnu ({v!r})")
            setattr(a, nom, m.group())
    if not a.playlist:
        p.error("la playlist à tenir à jour manque : --playlist ou SORTIES_PLAYLIST (dans le .env)")
    if not 0 <= a.top <= 200:
        p.error("--top : un nombre de 0 à 200")
    if a.depuis:
        try:
            datetime.date.fromisoformat(a.depuis)
        except ValueError:
            p.error("--depuis : date attendue au format AAAA-MM-JJ")
    return a


ARGS = _arguments()
PID = ARGS.playlist
EXCLU_PID = ARGS.exclusion
ETAT = HERE / ".sorties-etat.json"
CACHE = HERE / ".cache" / "sorties"
EXCLUSIONS = HERE / "sorties-exclusions.txt"
GARDES = HERE / "sorties-gardes.txt"   # artistes jamais retirés pour sommeil (facultatif : un nom par ligne)
POIDS = CACHE / "poids-artistes.json"   # poids et streams 24 mois par artiste : ne part jamais dans le dépôt public
REFORMES = HERE / "sorties-reformes.txt"   # artistes que MusicBrainz porte encore comme séparés / disparus à tort (reformation non enregistrée)
DEMI_VIE_LIKES = 2      # ans : un like de cet âge pèse la moitié d'un like d'aujourd'hui
BONUS_ALBUM = 1         # like d'un album à ≥ 2 likes de l'artiste, dans les 2 ans de sa sortie : poids × (1 + BONUS_ALBUM)
FENETRE_BONUS = 730     # jours après la sortie de l'album où le bonus s'applique
SEUIL_LIKES = 2.0       # somme des poids à atteindre pour entrer par les likes
SOMMEIL_JOURS = 1095    # un artiste du top 100 sans stream sur ces derniers jours (36 mois) sort de la liste
POIDS_VALIDITE = 28     # jours : au-delà, poids et streams sont recalculés (sinon relus tels quels)
FORMAT_LIKES = 2        # cache des likes : [id titre, artistes, added_at, id album, date de l'album] ; ancien format = relecture complète
MIN_TITRES = 7          # en dessous : EP (Stoned Jesus, 7 titres, était gardé)
ECART_REEDITION = 90    # jours : une édition « deluxe » sortie plus de 90 j après l'originale = réédition
RECENT = 21             # jours : une sortie plus récente peut ne pas être encore indexée par Spotify (retentée au passage suivant)
LIKES_COMPLET = 28      # jours : au-delà, les likes sont relus en entier (prise en compte des « unlike »)
FENETRE = 183           # jours : au-delà, l'album sort de la playlist (« 6 mois »)
TOP_STATSFM = 200       # artistes les plus écoutés (stats.fm, depuis toujours) ajoutés à la source
TOP_PRIORITE = ARGS.top    # les premiers du top (après exclus, 100 par défaut) : singles, EP et feats en plus des albums
FRAIS = 14              # jours : une fiche Deezer d'une sortie plus récente n'est pas mise en cache (elle peut encore bouger)
USER_STATSFM = ARGS.statsfm   # facultatif
VIEUX_TITRES = 2        # ans : un album dont la moitié des titres a un ISRC plus vieux = compilation / réédition
ECRIRE = ARGS.ecrire
MB_UA = "sorties-spotify/1.0 ( https://github.com/ThomasHMD/sorties-spotify )"
MB_REVERIF = 90         # jours : un artiste vivant (ou inconnu de MusicBrainz) est revérifié tous les 90 jours
MB_DELAI = 12           # mois : une sortie plus de 12 mois après la fin de l'artiste = archives (moins : sortie posthume récente, gardée)
MOTIFS_A_REVOIR = ("EP (", "artiste principal", "pas un album de cet artiste")   # écartés sous l'ancienne règle : revus pour le top 100
GENRES_ENFANTS = {95, 457}   # Deezer « Jeunesse », « Livres audio »
GENRES_OST = {173}           # Deezer « Films/Jeux vidéo » : pas de BO
RE_OST = re.compile(r"soundtrack|\bost\b|original score|bande originale|\bb\.?o\.?\b|motion picture|"
                    r"music from (the )?(film|series|movie|netflix|game)|\bfrom the (film|series|movie|netflix)|"
                    r"musique (du|de la) (film|série)|\(score\)|\bscore\b", re.I)
RE_LABEL_ENFANT = re.compile(r"jeunesse|kids|enfant|disney|junior", re.I)

VARIOUS = {"various artists", "multi interpretes", "verschiedene interpreten", "artisti vari", "artistes divers"}
RE_REMIX = re.compile(r"\bremix(es|ed)?\b|\bremixx\b|\brework(s|ed)?\b", re.I)
RE_REEDITION = re.compile(r"remaster|anniversary|anniversaire|expanded|r[ée][ée]dition|reissue|\bxx+\b|"
                          r"\bcollector|legacy edition|\barchives?\b|\b(19|20)\d\d (re)?mix\b|\bbest of\b|greatest hits|\blegends\b|"
                          r"\bessentials?\b|\bthe very best\b|\boldies\b|\binstrumentals?\b|"
                          r"\btake \d+\b|work tape|\bdemos?\b|\bouttakes?\b", re.I)   # prises d'archives
RE_LIVE = re.compile(r"\blive\b|\bunplugged\b|\ben concert\b|\bin concert\b", re.I)
RE_EDITION = re.compile(r"[(\[][^)\]]*(deluxe|edition|édition|version|bonus|extended)[^)\]]*[)\]]", re.I)
RE_ENFANT = re.compile(r"comptine|berceuse|enfant|\bkids?\b|children|lullab|nursery|kinder|\bb[ée]b[ée]s?\b|"
                       r"petit ours brun|disney|dessin anim|pour apprendre|pour les petits|p'?tits?\b", re.I)


def est_reedition(titre):
    """RE_REEDITION, sauf un titre fait de « X » seuls (« XXX » n'est pas un « XX anniversary »)."""
    return not re.fullmatch(r"x+", norm(titre)) and bool(RE_REEDITION.search(titre))


def a_revoir(entree):
    s = (entree or {}).get("statut", "")
    return s.startswith("écarté") and any(m in s for m in MOTIFS_A_REVOIR)


def annee_isrc(isrc, an):
    """Année de l'ISRC (sur 2 chiffres, ramenée au siècle plausible par rapport à `an`), ou None."""
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}\d{7}", isrc or ""):
        return None
    y = int(isrc[5:7])
    return 2000 + y if y <= an % 100 else 1900 + y


def position(dates, d):
    """Index d'insertion dans une playlist triée par date décroissante : juste avant le premier titre pas plus récent."""
    for i, x in enumerate(dates):
        if x <= d:
            return i
    return len(dates)


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def base(nom):
    """Titre sans les mentions d'édition : « Lonely God (Deluxe Edition) » -> « lonely god »."""
    return norm(re.sub(r"[(\[][^)\]]*[)\]]", "", nom).split(" - ")[0])


def jour(d):
    try:
        return datetime.date.fromisoformat(d) if d and len(d) == 10 and not d.endswith("-00") else None
    except ValueError:
        return None


def lire_json(p, defaut):
    return json.loads(p.read_text()) if p.exists() else defaut


def ecrire_json(p, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    tmp.replace(p)


# ---------------------------------------------------------------- MusicBrainz : artiste disparu / groupe séparé
# API publique, 1 requête/s au plus. Cache permanent .cache/sorties/musicbrainz.json : id Spotify -> {mbid, nom, type, fin,
# verifie}. Un artiste disparu (fin connue) ne change plus : jamais relu. Un vivant, ou un inconnu de MusicBrainz : relu tous
# les 90 jours. Une panne ou une réponse ambiguë ne conclut rien (et ne s'écrit pas en cache) : jamais un blocage.
MB_APPELS = [0]
_mb_dernier = [0.0]
_mb_cache = [None]


def _mb(chemin):
    """GET MusicBrainz -> JSON, {} si 404, None si panne."""
    for essai in range(3):
        dt = time.time() - _mb_dernier[0]
        if dt < 1.1:
            time.sleep(1.1 - dt)
        _mb_dernier[0] = time.time()
        MB_APPELS[0] += 1
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    "https://musicbrainz.org/ws/2/" + chemin, headers={"User-Agent": MB_UA, "Accept": "application/json"}),
                    timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {}
            if e.code in (429, 503):
                time.sleep(5 * (essai + 1))
                continue
            return None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            time.sleep(3)
    return None


def _mb_fiche(a):
    """Fiche MusicBrainz d'un artiste -> {mbid, nom, type, fin} (fin = 'AAAA' / 'AAAA-MM' / 'AAAA-MM-JJ' ou None)."""
    ls = a.get("life-span") or {}
    fin = ls.get("end") if ls.get("ended") else None
    return {"mbid": a["id"], "nom": a.get("name"), "type": a.get("type"), "fin": fin or None}


def musicbrainz(spids, nom):
    """Fiche MusicBrainz de l'artiste (ids Spotify essayés dans l'ordre, puis le nom), ou None si rien de sûr.
    Résolution : lien URL Spotify -> artiste. À défaut, recherche par nom : un seul artiste au score 100 et au nom identique."""
    if _mb_cache[0] is None:
        _mb_cache[0] = lire_json(CACHE / "musicbrainz.json", {})
    cache = _mb_cache[0]
    spids = [spids] if isinstance(spids, str) else list(spids)
    cle = spids[0]
    c = cache.get(cle)
    if c and (c.get("fin") or (datetime.date.today() - datetime.date.fromisoformat(c["verifie"])).days < MB_REVERIF):
        return c if c.get("mbid") else None
    fiche, panne = None, False
    for i in spids[:3]:
        r = _mb("url?resource=" + urllib.parse.quote(f"https://open.spotify.com/artist/{i}", safe="") + "&inc=artist-rels&fmt=json")
        if r is None:
            panne = True
            continue
        arts = [rel["artist"] for rel in r.get("relations", []) if rel.get("artist")]
        if arts:
            r2 = _mb(f"artist/{arts[0]['id']}?fmt=json")
            if r2 and r2.get("id"):
                fiche = _mb_fiche(r2)
                break
            panne = panne or r2 is None
    if not fiche and not panne:
        r = _mb("artist?fmt=json&limit=5&query=" + urllib.parse.quote(f'artist:"{nom}"'))
        if r is None:
            panne = True
        else:
            bons = [a for a in r.get("artists", []) if a.get("score") == 100 and norm(a.get("name")) == norm(nom)]
            if len(bons) == 1:
                fiche = _mb_fiche(bons[0])
    if panne and not fiche:
        return c if c and c.get("mbid") else None   # rien conclu, rien écrit : retenté au prochain passage
    cache[cle] = {**(fiche or {"mbid": None, "nom": nom, "type": None, "fin": None}), "verifie": datetime.date.today().isoformat()}
    ecrire_json(CACHE / "musicbrainz.json", cache)
    return fiche and cache[cle]


def _date_mb(d, fin_de_periode):
    """'AAAA' / 'AAAA-MM' / 'AAAA-MM-JJ' -> date (jour le plus tardif possible si fin_de_periode, sinon le plus tôt)."""
    p = [int(x) for x in re.findall(r"\d+", d or "")][:3]
    if not p:
        return None
    try:
        if len(p) == 3:
            return datetime.date(*p)
        if len(p) == 2:
            m = datetime.date(p[0], p[1], 1)
            return (datetime.date(p[0] + (p[1] == 12), p[1] % 12 + 1, 1) - datetime.timedelta(days=1)) if fin_de_periode else m
        return datetime.date(p[0], 12, 31) if fin_de_periode else datetime.date(p[0], 1, 1)
    except ValueError:
        return None


def reformes():
    """Noms normalisés de sorties-reformes.txt (un par ligne, # = commentaire) : jamais traités comme séparés ou disparus."""
    if not REFORMES.exists():
        return set()
    return {norm(l.split("#")[0]) for l in REFORMES.read_text().splitlines() if l.split("#")[0].strip()}


def motif_archives(spids, nom, date_sortie):
    """« archives (artiste disparu le AAAA-MM-JJ) » / « archives (groupe séparé en AAAA) » si l'artiste a une fin de vie connue
    plus de MB_DELAI mois avant la sortie ; sinon None (vivant, fin inconnue, absent de MusicBrainz, sortie posthume récente)."""
    if norm(nom) in reformes():
        return None
    f = musicbrainz(spids, nom)
    if not f or not f.get("fin"):
        return None
    fin, sortie = _date_mb(f["fin"], True), _date_mb(date_sortie if isinstance(date_sortie, str) else date_sortie.isoformat(), False)
    if not fin or not sortie or (sortie - fin).days <= MB_DELAI * 30.44:
        return None
    return (f"archives (artiste disparu le {f['fin']})" if f.get("type") == "Person"
            else f"archives (groupe séparé en {f['fin'][:4]})")


# ---------------------------------------------------------------- Deezer (API publique, ~50 requêtes / 5 s)
_dz_dernier = [0.0]
DZ_APPELS = [0]


def deezer(chemin):
    url = chemin if chemin.startswith("http") else f"https://api.deezer.com/{chemin.lstrip('/')}"
    for essai in range(6):
        attente = 0.13 - (time.monotonic() - _dz_dernier[0])
        if attente > 0:
            time.sleep(attente)
        _dz_dernier[0] = time.monotonic()
        DZ_APPELS[0] += 1
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "sorties/1.0"}), timeout=30) as r:
                d = json.loads(r.read())
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            time.sleep(2 * (essai + 1))
            continue
        err = d.get("error") if isinstance(d, dict) else None
        if err:
            # Quota Deezer = HTTP 200 + {"error": {"code": 4}} : jamais pris pour « rien trouvé »
            if err.get("code") in (4, 700) or "quota" in str(err.get("message", "")).lower():
                time.sleep(5 * (essai + 1))
                continue
            if err.get("code") == 800:   # objet introuvable
                return None
            raise RuntimeError(f"Deezer {url} : {err}")
        return d
    raise RuntimeError(f"Deezer {url} : 6 essais épuisés")


def deezer_tout(chemin):
    tout, url = [], chemin
    while url:
        d = deezer(url) or {}
        tout.extend(d.get("data", []))
        url = d.get("next")
    return tout


# Fiches Deezer en cache disque permanent (une sortie ou un titre ne change pas : date, artistes, crédits) :
# les dates d'albums servent aux feats, qu'on retrouve sur des centaines d'albums d'autres artistes.
_cache_dz = {"albums": None, "titres": None}


def _charge(nom):
    if _cache_dz[nom] is None:
        _cache_dz[nom] = lire_json(CACHE / f"deezer-{nom}.json", {})
    return _cache_dz[nom]


def sauver_caches():
    for nom, c in _cache_dz.items():
        if c is not None:
            ecrire_json(CACHE / f"deezer-{nom}.json", c)


def _en_cache(nom, cle, fiche, date):
    d = jour(date)
    if d and (datetime.date.today() - d).days > FRAIS:
        _charge(nom)[str(cle)] = fiche
    return fiche


def fiche_album(i):
    """Fiche d'album Deezer réduite à ce que le script lit (même forme que la réponse de l'API)."""
    c = _charge("albums")
    if str(i) in c:
        return c[str(i)]
    f = deezer(f"album/{i}")
    if not f:
        return None
    mince = {"id": f["id"], "title": f.get("title"), "release_date": f.get("release_date"), "record_type": f.get("record_type"),
             "nb_tracks": f.get("nb_tracks", 0), "genre_id": f.get("genre_id"), "label": f.get("label"),
             "artist": {"id": (f.get("artist") or {}).get("id"), "name": (f.get("artist") or {}).get("name")},
             "contributors": [{"id": x["id"], "name": x["name"]} for x in f.get("contributors", [])],
             "genres": {"data": [{"id": g["id"]} for g in (f.get("genres") or {}).get("data", [])]}}
    return _en_cache("albums", i, mince, mince["release_date"])


def fiche_titre(i):
    c = _charge("titres")
    if str(i) in c:
        return c[str(i)]
    f = deezer(f"track/{i}")
    if not f:
        return None
    mince = {"id": f["id"], "title": f.get("title"), "isrc": f.get("isrc"), "release_date": f.get("release_date"),
             "album": {"id": (f.get("album") or {}).get("id"), "title": (f.get("album") or {}).get("title")},
             "artist": {"id": (f.get("artist") or {}).get("id"), "name": (f.get("artist") or {}).get("name")},
             "contributors": [{"id": x["id"], "name": x["name"]} for x in f.get("contributors", [])]}
    return _en_cache("titres", i, mince, mince["release_date"])


# ---------------------------------------------------------------- Listes Spotify de l'utilisateur (en cache)
def likes_spotify():
    """[[id titre, [[id artiste, nom]…], added_at, id album, date de l'album]]. Relecture partielle (jusqu'au premier like connu),
    complète tous les 28 j, et d'office si le cache est dans l'ancien format (sans dates)."""
    p = CACHE / "likes.json"
    c = lire_json(p, {"complet": None, "titres": []})
    complet = (c.get("format") != FORMAT_LIKES or not c["complet"]
               or (datetime.date.today() - datetime.date.fromisoformat(c["complet"])).days > LIKES_COMPLET)
    connus = {t[0] for t in c["titres"]}
    nouveaux, url = [], "me/tracks?limit=50"
    while url:
        d = sp.requete("GET", url)
        stop = False
        for el in d.get("items", []):
            t = el.get("track") or {}
            if not t.get("id"):
                continue
            if not complet and t["id"] in connus:
                stop = True
                break
            al = t.get("album") or {}
            nouveaux.append([t["id"], [[a["id"], a["name"]] for a in t.get("artists", []) if a.get("id")],
                             el.get("added_at"), al.get("id"), al.get("release_date")])
        url = None if stop else d.get("next")
    if complet:
        c = {"format": FORMAT_LIKES, "complet": datetime.date.today().isoformat(), "titres": nouveaux}
    else:
        c["titres"] = nouveaux + c["titres"]
    ecrire_json(p, c)
    return c["titres"]


# ---------------------------------------------------------------- Poids des artistes (likes pondérés, streams 24 mois)
def score_likes(likes, as_of, demi_vie=DEMI_VIE_LIKES, bonus=BONUS_ALBUM):
    """likes : [(date du like, id album, date de sortie de l'album)] d'UN artiste. Rend (somme des poids, id du meilleur album,
    poids de cet album). Poids d'un like : 0.5 ** (âge en années / demi_vie), × (1 + bonus) si l'album compte ≥ 2 likes de
    l'artiste et que le like date de moins de FENETRE_BONUS jours après la sortie de l'album (7 jours de tolérance avant)."""
    par_album = Counter(a for _, a, _ in likes)
    tot, parts = 0.0, defaultdict(float)
    for d, a, rel in likes:
        w = 0.5 ** (max((as_of - d).days, 0) / 365.25 / demi_vie)
        if bonus and par_album[a] >= 2 and rel and -7 <= (d - rel).days <= FENETRE_BONUS:
            w *= 1 + bonus
        tot += w
        parts[a] += w
    meil = max(parts.items(), key=lambda kv: kv[1]) if parts else (None, 0.0)
    return tot, meil[0], meil[1]


def likes_par_artiste(likes, as_of):
    """{id artiste: [(date du like, id album, sortie de l'album)]} d'après le cache des likes."""
    out = defaultdict(list)
    for el in likes:
        d = jour((el[2] or "")[:10])
        if not d or d > as_of:
            continue
        rel = jour(el[4]) if el[4] else None
        for i, _ in el[1]:
            out[i].append((d, el[3], rel))
    return out


SF_APPELS = [0]


def statsfm_24_mois(aujourdhui):
    """{id Spotify: streams sur les SOMMEIL_JOURS derniers jours} (stats.fm, pagination par 500 jusqu'au bout) ; le plus grand
    nombre de streams quand un artiste a plusieurs ids Spotify, retrouvé ensuite par n'importe lequel."""
    fin = int(time.time() * 1000)
    debut = fin - SOMMEIL_JOURS * 86400 * 1000
    out, off = {}, 0
    while True:
        SF_APPELS[0] += 1
        with urllib.request.urlopen(urllib.request.Request(
                f"https://api.stats.fm/api/v1/users/{USER_STATSFM}/top/artists?after={debut}&before={fin}&limit=500&offset={off}",
                headers={"User-Agent": "sorties/1.0"}), timeout=30) as r:
            items = json.loads(r.read()).get("items", [])
        for it in items:
            for i in it["artist"].get("externalIds", {}).get("spotify", []) or []:
                out[i] = max(out.get(i, 0), it["streams"])
        if len(items) < 500:
            return out
        off += 500
        time.sleep(0.3)


def poids_cache(likes, aujourdhui):
    """Poids de likes par artiste et streams 24 mois, calculés une fois puis relus tels quels (POIDS). Recalcul seulement si le
    fichier a plus de POIDS_VALIDITE jours, si le modèle a changé ou si les likes ont changé depuis ; les streams ne sont
    relus sur stats.fm qu'au bout de POIDS_VALIDITE jours. Rend (contenu, recalculé ?)."""
    sig = hashlib.sha1(",".join(sorted(t[0] for t in likes)).encode()).hexdigest()[:16]
    modele = {"demi_vie_ans": DEMI_VIE_LIKES, "bonus_album": BONUS_ALBUM, "fenetre_bonus_jours": FENETRE_BONUS,
              "sommeil_jours": SOMMEIL_JOURS}
    c = lire_json(POIDS, {})
    age = (aujourdhui - datetime.date.fromisoformat(c["calcule"])).days if c.get("calcule") else None
    perime = age is None or age > POIDS_VALIDITE or c.get("modele") != modele
    if not perime and c.get("likes_sig") == sig:
        return c, False
    streams = c.get("streams_24m", {}) if not perime else None
    if streams is None and USER_STATSFM:
        streams = statsfm_24_mois(aujourdhui)
    par_artiste = likes_par_artiste(likes, aujourdhui)
    return {"calcule": aujourdhui.isoformat() if perime else c["calcule"], "poids_le": aujourdhui.isoformat(),
            "likes_sig": sig, "modele": modele, "streams_24m": streams or {},
            "poids": {i: round(score_likes(l, aujourdhui)[0], 4) for i, l in par_artiste.items()},
            "likes_bruts": {i: len(l) for i, l in par_artiste.items()}}, True


def en_sommeil(top, top_ids, noirs, streams, suivis, compte, gardes_noms=frozenset()):
    """Parmi les TOP_PRIORITE premiers du top (après liste noire), ceux sans aucun stream sur SOMMEIL_JOURS jours :
    ([(id, nom) retirés], [(id, nom) gardés car suivis ET au moins un like, ou listés dans GARDES]). Les artistes qui remontent pour recompléter le top
    sont testés aussi, jusqu'à TOP_PRIORITE artistes gardés."""
    retires, gardes, places = [], [], 0
    for i, n in [(i, n) for i, n in top.items() if norm(n) not in noirs]:
        if places >= TOP_PRIORITE:
            break
        ids = top_ids.get(i, {i}) | {i}
        if max(streams.get(x, 0) for x in ids) == 0:
            if norm(n) not in gardes_noms and not (any(x in suivis for x in ids) and sum(compte.get(x, 0) for x in ids) >= 1):
                retires.append((i, n))
                continue
            gardes.append((i, n))
        places += 1
    return retires, gardes


def liste_en_cache(nom, chemin, cle=None):
    d = sp.pages(chemin, cle=cle)
    ecrire_json(CACHE / f"{nom}.json", d)
    return d


# ---------------------------------------------------------------- Correspondance Spotify -> Deezer
def deezer_artiste(nom, table):
    """Id Deezer de l'artiste : nom normalisé identique, puis le plus de fans (sinon homonymes et profils fantômes)."""
    if nom in table:
        return table[nom]
    r = deezer("search/artist?limit=25&q=" + urllib.parse.quote(nom)) or {}
    exacts = [a for a in r.get("data", []) if norm(a["name"]) == norm(nom)]
    table[nom] = max(exacts, key=lambda a: a.get("nb_fan", 0))["id"] if exacts else None
    return table[nom]


def spotify_album(titre, artistes_dz, ids_sp, date):
    """Retrouve l'album sur Spotify par recherche : artiste dans nos artistes, type album, date à ±7 j."""
    for q in (f'album:"{titre}" artist:"{artistes_dz[0]}"', f"{artistes_dz[0]} {base(titre)}"):
        d = sp.requete("GET", "search?type=album&limit=10&market=FR&q=" + urllib.parse.quote(q))
        bons = [a for a in d["albums"]["items"]
                if a and a.get("album_type") == "album"
                and any(x["id"] in ids_sp for x in a["artists"])
                and base(a["name"]) == base(titre)
                and jour(a.get("release_date")) and abs((jour(a["release_date"]) - date).days) <= 35]
        if bons:
            bons.sort(key=lambda a: (norm(a["name"]) != norm(titre), abs((jour(a["release_date"]) - date).days)))
            return bons[0]
    return None


SP_APPELS = [0]
_sp_requete = sp.requete


def _sp_compte(*a, **k):
    SP_APPELS[0] += 1
    return _sp_requete(*a, **k)


sp.requete = _sp_compte   # `sp.pages` appelle la même fonction : tous les appels Spotify sont comptés


def spotify_titre(cache, isrc, titre, nom, spids, date, fen_debut):
    """Retrouve un titre sur Spotify : d'abord par ISRC, puis artiste + titre. L'id Spotify de l'artiste du top 100 (`spid`)
    (un de ses ids) doit être crédité sur le titre (homonymes), le titre lisible, l'album daté dans la fenêtre (sinon il serait retiré au
    passage suivant). Rend (titre Spotify ou None, remarque)."""
    cle = f"{isrc}|{','.join(sorted(spids))}"
    if isrc and cle in cache:
        return cache[cle], None
    requetes = ([f"isrc:{isrc}"] if isrc else []) + [f'track:"{titre.replace(chr(34), " ")}" artist:"{nom.replace(chr(34), " ")}"']
    vus_ailleurs = 0
    for q in requetes:
        d = sp.requete("GET", "search?type=track&limit=10&market=FR&q=" + urllib.parse.quote(q))
        bons = []
        for t in d["tracks"]["items"]:
            if not t or t.get("is_playable") is False or not spids & {a["id"] for a in t["artists"]}:
                continue
            if not q.startswith("isrc:") and base(t["name"]) != base(titre):
                continue
            da = jour(t["album"].get("release_date"))
            if not da:
                continue
            if da < fen_debut or (not q.startswith("isrc:") and abs((da - date).days) > 7):
                vus_ailleurs += 1
                continue
            bons.append((t["album"].get("album_type") == "compilation", abs((da - date).days), t, da))
        if bons:
            bons.sort(key=lambda b: b[:2])
            _, ecart, t, da = bons[0]
            res = {"uri": t["uri"], "id": t["id"], "nom": t["name"], "album": t["album"]["name"], "album_id": t["album"]["id"],
                   "album_type": t["album"].get("album_type"), "date": da.isoformat(),
                   "artistes": [a["name"] for a in t["artists"]]}
            if isrc:
                cache[cle] = res
            return res, (f"date Spotify à {ecart} j de Deezer" if ecart > 7 else None)
    return None, ("Spotify ne l'a que dans une sortie plus ancienne que la fenêtre" if vus_ailleurs else None)


def liste_des_artistes():
    """La liste des artistes (suivis ∪ albums enregistrés ∪ likes pondérés ∪ top 200 stats.fm), moins les artistes du top 100
    en sommeil. Rend un dict : suivis, enr, likes, noms, top, top_ids, ids_sp, noirs, likes_in, sommeil (retirés, gardés)."""
    aujourdhui = datetime.date.today()
    suivis = {a["id"]: a["name"] for a in liste_en_cache("suivis", "me/following?type=artist&limit=50", cle="artists")}
    albums_enr = liste_en_cache("albums", "me/albums?limit=50")
    enr = {ar["id"]: ar["name"] for el in albums_enr for ar in el["album"]["artists"]}
    likes = likes_spotify()
    compte, noms = Counter(), {}
    for el in likes:
        for i, n in el[1]:
            compte[i] += 1
            noms[i] = n
    top, top_ids = {}, {}   # id Spotify (le 1er) -> nom ; -> tous les ids Spotify de stats.fm pour cet artiste (le 1er est parfois un profil fantôme)
    if USER_STATSFM:
        for off in range(0, TOP_STATSFM, 50):
            SF_APPELS[0] += 1
            with urllib.request.urlopen(urllib.request.Request(
                    f"https://api.stats.fm/api/v1/users/{USER_STATSFM}/top/artists?range=lifetime&limit=50&offset={off}",
                    headers={"User-Agent": "sorties/1.0"}), timeout=30) as r:
                for it in json.loads(r.read()).get("items", []):
                    tous = it["artist"].get("externalIds", {}).get("spotify", [])
                    for i in tous[:1]:
                        top[i] = it["artist"]["name"]
                        top_ids[i] = set(tous)
    noms.update(top)
    noms.update(enr)
    noms.update(suivis)
    noirs = {norm(l.split("#")[0]) for l in (EXCLUSIONS.read_text().splitlines() if EXCLUSIONS.exists() else [])
             if l.split("#")[0].strip()}
    # Poids des likes et streams 24 mois : calculés une fois (POIDS), relus tels quels tant que rien n'a changé
    poids, recalcule = poids_cache(likes, aujourdhui)
    likes_in = {i for i, w in poids["poids"].items() if w >= SEUIL_LIKES}
    gardes_noms = {norm(l.split("#")[0]) for l in (GARDES.read_text().splitlines() if GARDES.exists() else []) if l.split("#")[0].strip()}
    retires, gardes = en_sommeil(top, top_ids, noirs, poids["streams_24m"], suivis, compte, gardes_noms) if top else ([], [])
    if recalcule:
        top_rang = {i: r for r, i in enumerate(top, 1)}
        s24 = lambda i: max([poids["streams_24m"].get(x, 0) for x in top_ids.get(i, {i}) | {i}])
        poids["artistes"] = {i: {"nom": noms.get(i), "likes_bruts": poids["likes_bruts"].get(i, 0), "poids": poids["poids"].get(i, 0.0),
                                 "entre_par_likes": i in likes_in, "rang_top": top_rang.get(i),
                                 "streams_24m": s24(i) if i in top else poids["streams_24m"].get(i, 0)}
                             for i in set(poids["poids"]) | set(top)}
        poids["sommeil"] = {"retires": [n for _, n in retires], "gardes_suivis_et_likes": [n for _, n in gardes]}
        ecrire_json(POIDS, poids)
    sortis = set()   # tous les ids (et homonymes exacts) des artistes en sommeil : retirés de toutes les sources
    for i, n in retires:
        sortis |= top_ids.get(i, set()) | {i} | {x for x, nm in noms.items() if norm(nm) == norm(n)}
        top.pop(i, None)
        top_ids.pop(i, None)
    ids_sp = (set(suivis) | set(enr) | likes_in | set(top)) - sortis
    print(f"[2] artistes : {len(suivis)} suivis, {len(enr)} d'albums enregistrés, {len(likes_in)} par likes pondérés "
          f"(seuil {SEUIL_LIKES}, {len(likes)} likes), {len(top)} du top stats.fm → {len(ids_sp)}", flush=True)
    print(f"[2] top {TOP_PRIORITE} en sommeil (0 stream sur {SOMMEIL_JOURS // 30} mois) : {len(retires)} retiré(s) : "
          f"{', '.join(n for _, n in retires) or 'aucun'} ; gardés (suivis et likés, ou dans sorties-gardes.txt) : "
          f"{', '.join(n for _, n in gardes) or 'aucun'}"
          f"{'' if recalcule else ' [poids relus du cache]'}", flush=True)
    return {"suivis": suivis, "enr": enr, "likes": likes, "noms": noms, "top": top, "top_ids": top_ids, "ids_sp": ids_sp,
            "noirs": noirs, "likes_in": likes_in, "sommeil": (retires, gardes)}


def main():
    etat = lire_json(ETAT, {"dernier_passage": None, "albums": {}})
    vus = etat["albums"]
    aujourdhui = datetime.date.today()
    if ARGS.depuis:
        depuis = datetime.date.fromisoformat(ARGS.depuis)
    else:
        # Toute la fenêtre de 6 mois à chaque passage. Ce qui est dans `vus` reste respecté : un album écarté ou retiré à la main ne revient pas.
        depuis = aujourdhui - datetime.timedelta(days=FENETRE)
    print(f"Fenêtre : sorties du {depuis} au {aujourdhui}", flush=True)

    # 1. Ce qui est déjà dans la playlist (y compris ajouté à la main) : jamais reproposé
    present = {}   # (artiste normalisé, titre de base de l'ALBUM) -> nom
    perimes = []   # titres d'albums sortis il y a plus de FENETRE jours
    entrees = []   # la playlist dans l'ordre : uri, date de l'album (prolongée vers le bas si imprécise), artistes crédités…
    present_titres = {}   # (artiste normalisé, titre de base du TITRE) -> [entrées] : jamais de titre en double
    fen_debut = aujourdhui - datetime.timedelta(days=FENETRE)
    for el in sp.pages(f"playlists/{PID}/items?limit=100"):
        t = sp.titre_de(el)
        da = jour((t or {}).get("album", {}).get("release_date"))
        if t and da and (aujourdhui - da).days > FENETRE:
            perimes.append((t["uri"], f"{t['album']['artists'][0]['name']} — {t['album']['name']}"))
        if t and t.get("album"):
            for ar in t["album"]["artists"]:
                present[(norm(ar["name"]), base(t["album"]["name"]))] = t["album"]["name"]
        if t and t.get("uri"):
            e = {"uri": t["uri"], "date": da, "album_id": t["album"]["id"], "album_type": t["album"].get("album_type"),
                 "total": t["album"].get("total_tracks", 0), "album": t["album"]["name"], "titre": t["name"],
                 "artistes": [a["name"] for a in t["artists"]], "perime": bool(da and (aujourdhui - da).days > FENETRE)}
            entrees.append(e)
            for ar in t["artists"]:
                present_titres.setdefault((norm(ar["name"]), base(t["name"])), []).append(e)
    present_uris = {e["uri"] for e in entrees}
    print(f"[1] playlist : {len(set(present.values()))} albums présents, {len(entrees)} titres", flush=True)

    # 2. Artistes : suivis ∪ albums enregistrés ∪ likes pondérés ∪ top 200 stats.fm, moins le top 100 en sommeil
    A = liste_des_artistes()
    suivis, enr, likes, noms, top, top_ids, ids_sp, noirs = (A[k] for k in (
        "suivis", "enr", "likes", "noms", "top", "top_ids", "ids_sp", "noirs"))

    spid_de = {}   # nom -> id Spotify (le top stats.fm d'abord) : sert à interroger MusicBrainz
    for i in list(top) + sorted(ids_sp - set(top)):
        spid_de.setdefault(noms[i], i)

    def archives(nom, date):
        """Motif « archives (artiste disparu / groupe séparé) » d'après MusicBrainz, ou None. Appelé au plus tard (après les filtres gratuits)."""
        i = spid_de.get(nom)
        if not i:
            return None
        return motif_archives([i] + sorted(top_ids.get(i, set()) - {i}), nom, date)

    exclus_playlist = set()
    for el in (sp.pages(f"playlists/{EXCLU_PID}/items?limit=100") if EXCLU_PID else []):
        for ar in (sp.titre_de(el) or {}).get("artists", []):
            exclus_playlist.add(norm(ar["name"]))
    print(f"[2] exclusions : {len(exclus_playlist)} artistes de la playlist d'exclusion, {len(noirs)} dans {EXCLUSIONS.name}", flush=True)
    # Top prioritaire : seule la liste noire retire un artiste de la liste (un artiste très écouté peut avoir un titre dans
    # la playlist d'exclusion). Pour lui, la playlist d'exclusion ne vaut pas pour lui-même.
    top100 = [(i, n) for i, n in top.items() if norm(n) not in noirs][:TOP_PRIORITE]
    exclus_top = sorted(n for _, n in top100 if norm(n) in exclus_playlist)
    print(f"[2] top {TOP_PRIORITE} : {len(top100)} artistes ; dont aussi dans la playlist d'exclusion (gardés : seule la liste noire les retire) : "
          f"{', '.join(exclus_top) or 'aucun'}", flush=True)

    def exclus(noms_, source=""):
        """Vrai si l'un des artistes crédités est en liste noire ou dans la playlist d'exclusion (sauf l'artiste du top lui-même)."""
        return any(norm(n) in noirs or (norm(n) in exclus_playlist and norm(n) != norm(source)) for n in noms_)

    # 3. Discographies Deezer
    table = lire_json(CACHE / "deezer-artistes.json", {})
    noms_sp = sorted({noms[i] for i in ids_sp})
    dz_ids, introuvables = {}, []
    for n, nom in enumerate(noms_sp, 1):
        dz = deezer_artiste(nom, table)
        if dz:
            dz_ids[dz] = nom
        else:
            introuvables.append(nom)
        if n % 100 == 0:
            ecrire_json(CACHE / "deezer-artistes.json", table)
            print(f"    correspondance {n}/{len(noms_sp)}", flush=True)
    ecrire_json(CACHE / "deezer-artistes.json", table)
    print(f"[3] {len(dz_ids)} artistes sur Deezer, {len(introuvables)} introuvables"
          + (f" : {', '.join(introuvables[:40])}{' …' if len(introuvables) > 40 else ''}" if introuvables else ""), flush=True)

    dz_top = {}   # id Deezer -> (id Spotify, nom) des 100 premiers du top
    for spid, _ in top100:
        dz = table.get(noms[spid])
        if dz:
            dz_top[dz] = (top_ids[spid], noms[spid])
    print(f"[3] top {TOP_PRIORITE} stats.fm (après exclus) : {len(dz_top)} sur Deezer ; sans correspondance : "
          f"{', '.join(noms[i] for i, _ in top100 if not table.get(noms[i])) or 'aucun'}", flush=True)
    print("    " + " · ".join(f"{n}={dz}" for dz, (_, n) in dz_top.items()), flush=True)

    discos, candidats = {}, {}
    for n, dz in enumerate(dz_ids, 1):
        disco = deezer_tout(f"artist/{dz}/albums?limit=100")
        discos[dz] = disco
        for a in disco:
            da = jour(a.get("release_date"))
            if da and depuis <= da <= aujourdhui and a.get("record_type") in ("album", "compile"):
                if a["id"] not in candidats or (dz in dz_top and candidats[a["id"]][1] not in dz_top):
                    candidats[a["id"]] = (a, dz)   # l'artiste du top 100 passe avant les autres
        if n % 100 == 0:
            print(f"    discographies {n}/{len(dz_ids)}", flush=True)
    print(f"[3] {len(candidats)} albums Deezer dans la fenêtre", flush=True)

    # 4. Tri (les écartés sont notés par id Deezer : jamais repassés)
    ecarts, retenus, deja_la, titres_alb = [], [], [], {}

    def ecarter(a, artiste, motif):
        ecarts.append((a, artiste, motif))
        vus[f"dz:{a['id']}"] = {"statut": f"écarté : {motif}", "nom": a["title"], "date": a.get("release_date"),
                                "artiste": artiste}

    for a, dz in sorted(candidats.values(), key=lambda c: c[0]["release_date"], reverse=True):
        if f"dz:{a['id']}" in vus:
            continue
        nom = dz_ids[dz]
        titre = a["title"]
        if (norm(nom), base(titre)) in present:
            deja_la.append((a, nom))
            vus[f"dz:{a['id']}"] = {"statut": "présent", "nom": titre, "date": a["release_date"], "artiste": nom}
            continue
        if a.get("record_type") == "compile" or norm(nom) in VARIOUS:
            ecarter(a, nom, "compilation"); continue
        if norm(nom) in noirs or (norm(nom) in exclus_playlist and dz not in dz_top) or RE_ENFANT.search(titre):
            ecarter(a, nom, "enfants / liste noire"); continue
        if RE_OST.search(titre):
            ecarter(a, nom, "BO"); continue
        if RE_REMIX.search(titre):
            ecarter(a, nom, "remix"); continue
        if est_reedition(titre):
            ecarter(a, nom, "réédition (titre)"); continue
        if RE_LIVE.search(titre):
            ecarter(a, nom, "live (titre)"); continue
        if RE_EDITION.search(titre):
            da, b = jour(a["release_date"]), base(titre)
            orig = [x for x in discos[dz] if x["id"] != a["id"] and base(x["title"]) == b and jour(x.get("release_date"))
                    and (da - jour(x["release_date"])).days > ECART_REEDITION]
            if orig:
                ecarter(a, nom, f"réédition (original du {orig[0]['release_date']})"); continue
        fiche = fiche_album(a["id"])
        if not fiche:
            ecarter(a, nom, "fiche Deezer introuvable"); continue
        if fiche.get("artist", {}).get("id") != dz:
            if dz in dz_top:
                continue   # invité sur l'album d'un autre : seuls ses titres comptent (catégorie top 100, plus bas)
            ecarter(a, nom, f"artiste principal : {fiche.get('artist', {}).get('name')}"); continue
        contrib = [norm(c["name"]) for c in fiche.get("contributors", [])]
        if any(c in VARIOUS for c in contrib) or norm(fiche.get("artist", {}).get("name")) in VARIOUS:
            ecarter(a, nom, "compilation"); continue
        genres = {g["id"] for g in fiche.get("genres", {}).get("data", [])}
        if genres & GENRES_ENFANTS or fiche.get("genre_id") in GENRES_ENFANTS or RE_LABEL_ENFANT.search(fiche.get("label") or ""):
            ecarter(a, nom, "enfants (genre Deezer)"); continue
        if genres & GENRES_OST or fiche.get("genre_id") in GENRES_OST:
            ecarter(a, nom, "BO (genre Deezer)"); continue
        n_titres = fiche.get("nb_tracks", 0)
        if n_titres < MIN_TITRES:
            if dz in dz_top:
                continue   # EP d'un artiste du top 100 : pris comme EP (catégorie top 100, plus bas)
            ecarter(a, nom, f"EP ({n_titres} titres)"); continue
        pistes = deezer_tout(f"album/{a['id']}/tracks?limit=100")
        titres = [t["title"] for t in pistes]
        an = jour(a["release_date"]).year
        annees = [int(t["isrc"][5:7]) for t in pistes if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}\d{7}", t.get("isrc") or "")]
        vieux = [y for y in annees if (2000 + y if y <= an % 100 else 1900 + y) < an - VIEUX_TITRES + 1]
        if annees and len(vieux) * 2 >= len(annees):
            ecarter(a, nom, f"vieux titres ({len(vieux)}/{len(annees)} ISRC d'avant {an - VIEUX_TITRES + 1})"); continue
        if titres and sum(bool(RE_LIVE.search(t)) for t in titres) * 2 >= len(titres):
            ecarter(a, nom, "live (titres)"); continue
        if RE_ENFANT.search(" ".join(titres[:6])):
            ecarter(a, nom, "enfants (titres)"); continue
        m = archives(nom, a["release_date"])
        if m:
            ecarter(a, nom, m); continue
        titres_alb[a["id"]] = titres
        retenus.append((a, nom, n_titres))

    # Doublons dans la fenêtre (U2 « Carnaval De Luz » et sa Deluxe à un jour d'écart) : la version sans mention gagne
    groupes = {}
    for r in retenus:
        groupes.setdefault((norm(r[1]), base(r[0]["title"])), []).append(r)
    ajouts = []
    for versions in groupes.values():
        versions.sort(key=lambda v: (bool(RE_EDITION.search(v[0]["title"])), v[0]["release_date"]))
        ajouts.append(versions[0])
        for a, nom, _ in versions[1:]:
            ecarter(a, nom, f"doublon de « {versions[0][0]['title']} »")
    ajouts.sort(key=lambda v: v[0]["release_date"], reverse=True)


    # 4b. Top 100 stats.fm : singles, EP (même invité) et feats, en plus des albums. Fenêtre entière de FENETRE jours.
    ecarts2, deja2 = [], []   # (date, artiste source, titre, motif) ; (date, artiste source, titre, déjà là)
    cands, kinds, traites_rel, pendant = [], {}, {}, set()

    def ecarter2(date, source, titre, motif, cle=None):
        ecarts2.append((date, source, titre, motif))
        if cle:
            vus[cle] = {"statut": f"écarté : {motif}", "nom": titre, "date": date, "artiste": source}

    def noms_de(f):
        return [(f.get("artist") or {}).get("name") or ""] + [c["name"] for c in f.get("contributors", [])]

    def filtre_titre(titre):
        """Motif d'écart d'après un titre (d'album ou de piste), ou None."""
        if RE_ENFANT.search(titre):
            return "enfants (titre)"
        if RE_OST.search(titre):
            return "BO"
        if RE_REMIX.search(titre):
            return "remix"
        if est_reedition(titre):
            return "réédition (titre)"
        if RE_LIVE.search(titre):
            return "live (titre)"
        return None

    def filtre_album(f):
        """Motif d'écart d'après la fiche d'album (compilation, genre, label), ou None."""
        if f.get("record_type") == "compile" or norm((f.get("artist") or {}).get("name")) in VARIOUS \
                or any(norm(c["name"]) in VARIOUS for c in f.get("contributors", [])):
            return "compilation"
        genres = {g["id"] for g in f.get("genres", {}).get("data", [])}
        if genres & GENRES_ENFANTS or f.get("genre_id") in GENRES_ENFANTS or RE_LABEL_ENFANT.search(f.get("label") or ""):
            return "enfants (genre Deezer)"
        if genres & GENRES_OST or f.get("genre_id") in GENRES_OST:
            return "BO (genre Deezer)"
        return None

    def candidat(dz, rid, rtitre, date, t, credites, bloc, genre, cle_titre):
        spid, nom = dz_top[dz]
        if cle_titre and cle_titre in vus:
            return
        if exclus(credites, nom):
            ecarter2(date.isoformat(), nom, t["title"], "artiste exclu crédité", cle_titre); return
        m = filtre_titre(t["title"])
        if m:
            ecarter2(date.isoformat(), nom, t["title"], m, cle_titre); return
        ya = annee_isrc(t.get("isrc"), date.year)
        if ya and ya < date.year - VIEUX_TITRES + 1:
            ecarter2(date.isoformat(), nom, t["title"], f"vieux titre (ISRC de {ya})", cle_titre); return
        kinds[bloc] = genre
        cands.append({"dz": dz, "spid": spid, "nom": nom, "rid": rid, "rtitre": rtitre, "date": date, "tid": t["id"],
                      "titre": t["title"], "isrc": t.get("isrc"), "credites": {norm(c) for c in credites if c},
                      "porteur": (t.get("artist") or {}).get("name") or "", "bloc": bloc, "genre": genre})

    # 4b-1. Sorties listées dans la discographie Deezer de l'artiste : singles, EP, albums où il n'est qu'invité
    sorties = {}
    for dz in dz_top:
        for a in discos.get(dz, []):
            da = jour(a.get("release_date"))
            if da and fen_debut <= da <= aujourdhui and a.get("record_type") in ("single", "ep", "album"):
                sorties.setdefault(a["id"], (a, dz))
    for a, dz in sorted(sorties.values(), key=lambda x: x[0]["release_date"], reverse=True):
        spid, nom = dz_top[dz]
        cle, titre, da = f"dz:{a['id']}", a["title"], jour(a["release_date"])
        if cle in vus and not a_revoir(vus[cle]):
            continue
        fiche = fiche_album(a["id"])
        if not fiche:
            continue
        principal = (fiche.get("artist") or {}).get("id") == dz
        n_titres = fiche.get("nb_tracks", 0)
        if a["record_type"] == "album" and principal and n_titres >= MIN_TITRES and "pas un album" not in vus.get(cle, {}).get("statut", ""):
            continue   # un vrai album de l'artiste : règle d'origine (étape 4)
        m = filtre_titre(titre) or filtre_album(fiche) or (exclus(noms_de(fiche), nom) and principal and "artiste exclu crédité")
        if not m and RE_EDITION.search(titre):
            b = base(titre)
            orig = [x for x in discos[dz] if x["id"] != a["id"] and base(x["title"]) == b and jour(x.get("release_date"))
                    and (da - jour(x["release_date"])).days > ECART_REEDITION]
            if orig:
                m = f"réédition (original du {orig[0]['release_date']})"
        if m:
            ecarter2(a["release_date"], nom, titre, m, cle); continue
        pistes = deezer_tout(f"album/{a['id']}/tracks?limit=100")
        if principal:
            an = da.year
            annees = [annee_isrc(t.get("isrc"), an) for t in pistes]
            annees = [y for y in annees if y]
            vieux = [y for y in annees if y < an - VIEUX_TITRES + 1]
            if annees and len(vieux) * 2 >= len(annees):
                ecarter2(a["release_date"], nom, titre, f"vieux titres ({len(vieux)}/{len(annees)} ISRC)", cle); continue
            if pistes and sum(bool(RE_LIVE.search(t["title"])) for t in pistes) * 2 >= len(pistes):
                ecarter2(a["release_date"], nom, titre, "live (titres)", cle); continue
            genre = "single" if a["record_type"] == "single" else "EP"
            for t in pistes:
                if len(pistes) > 1 and filtre_titre(t["title"]):
                    ecarter2(a["release_date"], nom, f"{titre} / {t['title']}", filtre_titre(t["title"])); continue
                candidat(dz, a["id"], titre, da, {**t, "artist": t.get("artist") or fiche["artist"]}, noms_de(fiche) + [nom],
                         cle, genre, None)
        else:
            genre = "single (invité)" if a["record_type"] in ("single", "ep") else "feat"
            for t in pistes:
                ft = fiche_titre(t["id"])
                if ft and (dz in {c["id"] for c in ft["contributors"]} or ft["artist"]["id"] == dz):
                    candidat(dz, a["id"], titre, da, ft, [ft["artist"]["name"]] + [c["name"] for c in ft["contributors"]],
                             f"dzt:{ft['id']}", genre, f"dzt:{ft['id']}")
        traites_rel[cle] = (titre, a["release_date"], nom)

    # 4b-2. Feats sur l'album d'un autre, absents de la discographie : top 100 titres de l'artiste + titres « feat. <nom> »
    ids_disco = {dz: {x["id"] for x in discos.get(dz, [])} for dz in dz_top}
    for n, (dz, (spid, nom)) in enumerate(dz_top.items(), 1):
        tops = (deezer(f"artist/{dz}/top?limit=100") or {}).get("data", [])
        rech = (deezer("search/track?limit=100&q=" + urllib.parse.quote(f'"feat. {nom}"')) or {}).get("data", [])
        vus_t = set()
        for t in tops + [x for x in rech if norm(nom) in norm(x["title"])]:
            alb = t.get("album") or {}
            if t["id"] in vus_t or t["artist"]["id"] == dz or not alb.get("id") or alb["id"] in ids_disco[dz]:
                continue
            vus_t.add(t["id"])
            cle = f"dzt:{t['id']}"
            if cle in vus:
                continue
            fa = fiche_album(alb["id"])
            da = jour((fa or {}).get("release_date"))
            if not da or not (fen_debut <= da <= aujourdhui):
                continue
            m = filtre_album(fa) or filtre_titre(fa["title"])
            if m:
                ecarter2(fa["release_date"], nom, f"{t['title']} (sur « {fa['title']} »)", m, cle); continue
            ft = fiche_titre(t["id"])
            if not ft or dz not in ({c["id"] for c in ft["contributors"]} | {ft["artist"]["id"]}):
                continue   # simple homonymie dans le titre : pas un feat de cet artiste
            candidat(dz, alb["id"], fa["title"], da, ft, [ft["artist"]["name"]] + [c["name"] for c in ft["contributors"]],
                     cle, "single (invité)" if fa.get("record_type") in ("single", "ep") else "feat", cle)
        if n % 25 == 0:
            sauver_caches()
            print(f"    feats {n}/{len(dz_top)}", flush=True)
    sauver_caches()

    # 4b-3. Doublons : jamais un titre déjà dans la playlist, dans un album à ajouter, ou déjà retenu plus haut
    albums_prevus = {}
    for a, nom, _ in ajouts:
        for tt in titres_alb.get(a["id"], []):
            albums_prevus[(norm(nom), base(tt))] = a["title"]
    prevus, finals = {}, []
    for c in sorted(cands, key=lambda c: c["date"], reverse=True):
        bt = base(c["titre"])
        e = next((e for n in c["credites"] for e in present_titres.get((n, bt), [])), None)
        if e:
            deja2.append((c["date"].isoformat(), c["nom"], c["titre"], f"déjà dans la playlist ({e['album']})")); continue
        alb_p = next((albums_prevus[(n, bt)] for n in c["credites"] if (n, bt) in albums_prevus), None)
        if alb_p:
            ecarter2(c["date"].isoformat(), c["nom"], c["titre"], f"déjà dans l'album ajouté « {alb_p} »"); continue
        autre = next((prevus[(n, bt)] for n in c["credites"] if (n, bt) in prevus), None)
        if autre:
            ecarter2(c["date"].isoformat(), c["nom"], c["titre"], f"doublon de « {autre['rtitre']} »"); continue
        for n in c["credites"]:
            prevus[(n, bt)] = c
        finals.append(c)

    # 4b-3bis. Artiste disparu / groupe séparé (MusicBrainz) : seulement pour les titres encore retenus
    gardes_f = []
    for c in finals:
        m = archives(c["nom"], c["date"])
        if m:
            ecarter2(c["date"].isoformat(), c["nom"], c["titre"], m, c["bloc"])
        else:
            gardes_f.append(c)
    finals = gardes_f

    # 4b-4. Rapprochement Spotify (lecture seule), par ISRC puis artiste + titre
    sp_cache = lire_json(CACHE / "spotify-isrc.json", {})
    for c in finals:
        c["sp"], c["rem"] = spotify_titre(sp_cache, c["isrc"], c["titre"], c["nom"], c["spid"], c["date"], fen_debut)
    ecrire_json(CACHE / "spotify-isrc.json", sp_cache)
    blocs2, introuvables2 = {}, []
    for c in finals:
        blocs2.setdefault(c["bloc"], []).append(c)
    blocs_ok = []   # blocs prêts : dict(cle, genre, date, cands trouvés)
    for cle_b, liste in blocs2.items():
        trouves = [c for c in liste if c["sp"] and c["sp"]["uri"] not in present_uris]
        manquants = [c for c in liste if not c["sp"]]
        recent = (aujourdhui - liste[0]["date"]).days <= RECENT
        pendant.update(f"dz:{c['rid']}" for c in manquants)
        for c in manquants:
            introuvables2.append((c["date"].isoformat(), c["nom"], c["titre"], c["porteur"], c["rem"] or "introuvable par ISRC ni par titre"
                                  + (" (sortie récente : la sortie entière est retentée au prochain passage)" if recent and trouves else "")))
        if not trouves or (manquants and recent):
            continue
        blocs_ok.append({"cle": cle_b, "genre": kinds[cle_b], "date": jour(trouves[0]["sp"]["date"]) or trouves[0]["date"],
                         "titres": trouves, "n": len(trouves)})

    # Retraits : albums de plus de 6 mois + titres de singles/feats repris dans un album qui arrive
    a_retirer = {u: n for u, n in perimes}
    doublons_albums = {}
    for a, nom, n in ajouts:
        for tt in titres_alb.get(a["id"], []):
            for e in present_titres.get((norm(nom), base(tt)), []):
                if (e["album_type"] != "album" or e["total"] < n) and e["uri"] not in a_retirer:
                    a_retirer[e["uri"]] = f"{e['artistes'][0]} — {e['titre']} (sur « {e['album']} »)"
                    doublons_albums[e["uri"]] = (a["title"], e["titre"], e["album"])

    def simuler(elements, retraits):
        """Positions d'insertion (index dans la playlist après retraits) : elements = [(clé, date, nombre)], du plus ancien."""
        dates, d_prec = [], datetime.date.max
        for e in entrees:
            if e["uri"] in retraits:
                continue
            d_prec = e["date"] or d_prec
            dates.append(d_prec)
        pos = {}
        for cle_e, d, n in sorted(elements, key=lambda x: x[1]):
            pos[cle_e] = position(dates, d)
            dates[pos[cle_e]:pos[cle_e]] = [d] * n
        return pos

    # 5. Compte rendu
    elements = [(("alb", a["id"]), jour(a["release_date"]), n) for a, _, n in ajouts] + \
               [(("bloc", b["cle"]), b["date"], b["n"]) for b in blocs_ok]
    pos = simuler(elements, set(a_retirer))
    print(f"\nDéjà dans la playlist, retrouvés : {len(deja_la)}/{len(set(present.values()))}")
    for a, nom in deja_la:
        print(f"  = {a['release_date']}  {nom} — {a['title']}")
    print(f"\n=== {len(ajouts)} album(s) à ajouter ===")
    for a, nom, n in sorted(ajouts, key=lambda v: v[0]["release_date"], reverse=True):
        print(f"  + {a['release_date']}  {nom} — {a['title']} ({n} titres)  [position {pos[('alb', a['id'])]}]")
    print(f"\n=== {len(ecarts)} écarté(s) ===")
    for a, nom, motif in sorted(ecarts, key=lambda e: e[0]["release_date"], reverse=True):
        print(f"  - {a['release_date']}  {nom} — {a['title']} : {motif}")

    def lister(titre, genres):
        sel = [b for b in sorted(blocs_ok, key=lambda b: b["date"], reverse=True) if b["genre"] in genres]
        print(f"\n=== Top 100 : {sum(b['n'] for b in sel)} titre(s) de {titre} à ajouter ({len(sel)} sortie(s)) ===")
        for b in sel:
            for c in b["titres"]:
                sup = c["sp"]
                extra = f" ; {c['rem']}" if c["rem"] else ""
                print(f"  + {c['date']}  {c['nom']} — {c['titre']}  [{b['genre']}, porteur : {c['porteur']}, artistes Spotify : {', '.join(sup['artistes'])}"
                      f"{' sur « ' + c['rtitre'] + ' »' if b['genre'] == 'feat' else ''}]  "
                      f"Spotify : {sup['album']} ({sup['album_type']}, {sup['date']}){extra}  [position {pos[('bloc', b['cle'])]}]")

    lister("singles / EP", ("single", "EP", "single (invité)"))
    lister("feats sur l'album d'un autre", ("feat",))
    print(f"\n=== Top 100 : {len(deja2)} titre(s) déjà dans la playlist ===")
    for d_, n_, t_, m_ in sorted(deja2, reverse=True):
        print(f"  = {d_}  {n_} — {t_} : {m_}")
    print(f"\n=== Top 100 : {len(ecarts2)} écarté(s) ===")
    for d_, n_, t_, m_ in sorted(ecarts2, reverse=True):
        print(f"  - {d_}  {n_} — {t_} : {m_}")
    print(f"\n=== Top 100 : {len(introuvables2)} titre(s) sans équivalent Spotify ===")
    for d_, n_, t_, por, m_ in sorted(introuvables2, reverse=True):
        print(f"  ? {d_}  {n_} — {t_} (porteur : {por}) : {m_}")
    print(f"\nAppels Deezer : {DZ_APPELS[0]}   Appels Spotify : {SP_APPELS[0]}   Appels stats.fm : {SF_APPELS[0]}   "
          f"Appels MusicBrainz : {MB_APPELS[0]}")

    sortants = sorted({n for _, n in perimes})
    print(f"\n=== {len(sortants)} album(s) de plus de 6 mois à retirer ===")
    for n in sortants:
        print(f"  × {n}")
    print(f"\n=== {len(doublons_albums)} titre(s) de single / feat retirés car repris dans un album qui arrive ===")
    for _, (alb_t, tit, alb_src) in doublons_albums.items():
        print(f"  × {tit} (sur « {alb_src} ») → album « {alb_t} »")

    if not ECRIRE:
        print("Essai à blanc : rien écrit, état inchangé (--ecrire pour ajouter).")
        return

    # 6. Écriture. D'abord tout ce qui se résout côté Spotify (albums : ancienne méthode ; titres : déjà fait), puis les
    #    retraits, puis les insertions du plus ancien au plus récent, chacune à sa place d'après la date de sortie.
    #    État sauvé après chaque ajout : un échec en route ne laisse pas d'ajout sans trace.
    ecrire_json(ETAT, etat)   # les écartés d'abord
    plan = []
    for a, nom, _ in ajouts:
        alb = spotify_album(a["title"], [nom], ids_sp, jour(a["release_date"]))
        if not alb:
            # Pas d'album de CET artiste sur Spotify : single pour Spotify (H JeuneCrack) ou homonyme Deezer (Teebs).
            # Artiste du top 100 : l'entrée sera revue au prochain passage (singles / EP, par ISRC).
            ecarter(a, nom, "pas un album de cet artiste sur Spotify (single ou homonyme)")
            ecrire_json(ETAT, etat)
            print(f"  · écarté : {nom} — {a['title']} (pas un album de cet artiste sur Spotify)", flush=True)
            continue
        pistes_sp = sp.pages(f"albums/{alb['id']}/tracks?limit=50&market=from_token")   # lisibilité pour le compte de l'utilisateur
        uris = [t["uri"] for t in pistes_sp if t.get("is_playable", True)]
        if len(uris) < len(pistes_sp):
            print(f"  ! {nom} — {alb['name']} : {len(pistes_sp) - len(uris)} titre(s) non lisible(s) écarté(s)", flush=True)
        if not uris:
            continue   # pas encore lisible : retenté au prochain passage
        plan.append({"date": jour(a["release_date"]), "uris": uris, "cle": f"dz:{a['id']}", "titre_dz": a["title"],
                     "val": {"statut": f"ajouté le {aujourdhui}", "nom": a["title"], "date": a["release_date"],
                             "artiste": nom, "spotify": alb["id"]}, "label": f"{nom} — {alb['name']}"})
    for b in blocs_ok:
        c0 = b["titres"][0]
        val = {"statut": f"ajouté le {aujourdhui}", "nom": c0["rtitre"] if b["cle"].startswith("dz:") else c0["titre"],
               "date": c0["date"].isoformat(), "artiste": c0["nom"], "top100": b["genre"]}
        plan.append({"date": b["date"], "uris": [c["sp"]["uri"] for c in b["titres"]], "cle": b["cle"], "val": val,
                     "label": f"{c0['nom']} — {c0['titre']}" + (f" (+{b['n'] - 1})" if b["n"] > 1 else "") + f" [{b['genre']}]"})
    titres_plan = {x["titre_dz"] for x in plan if "titre_dz" in x}
    retraits = {u for u, _ in perimes} | {u for u, (t, _, _) in doublons_albums.items() if t in titres_plan}
    for i in range(0, len(retraits), 100):
        sp.requete("DELETE", f"playlists/{PID}/items", {"items": [{"uri": u} for u in list(retraits)[i:i + 100]]})
    if retraits:
        print(f"  Retirés : {len(sortants)} album(s) de plus de 6 mois ({len(perimes)} titres) et "
              f"{len(retraits) - len({u for u, _ in perimes})} titre(s) de singles repris dans un album")
    dates, d_prec = [], datetime.date.max
    for e in entrees:
        if e["uri"] not in retraits:
            d_prec = e["date"] or d_prec
            dates.append(d_prec)
    n_ajouts = 0
    for x in sorted(plan, key=lambda x: x["date"]):
        uris = [u for u in x["uris"] if u not in present_uris or u in retraits]
        if not uris:
            continue
        p0 = position(dates, x["date"])
        for i in range(0, len(uris), 100):
            sp.requete("POST", f"playlists/{PID}/items", {"uris": uris[i:i + 100], "position": p0 + i})
        dates[p0:p0] = [x["date"]] * len(uris)
        vus[x["cle"]] = x["val"]
        ecrire_json(ETAT, etat)
        n_ajouts += 1
        print(f"  ✓ {x['label']} ({len(uris)} titres, position {p0})", flush=True)
    # Sorties du top 100 examinées jusqu'au bout (rien en attente) : plus revues, sauf si ajoutées ci-dessus
    for cle, (tt, dd, nn) in traites_rel.items():
        if cle not in pendant and (cle not in vus or a_revoir(vus[cle])):
            vus[cle] = {"statut": "traité (top 100)", "nom": tt, "date": dd, "artiste": nn}
    etat["dernier_passage"] = aujourdhui.isoformat()
    ecrire_json(ETAT, etat)
    print(f"Écrit : {n_ajouts} ajout(s) dans la playlist.")


def deplacements(actuel, cible):
    """Déplacements (range_start, insert_before, range_length) qui mènent de `actuel` à `cible` (mêmes URI, sans
    répétition). Un titre déplacé garde sa date d'ajout dans Spotify, une playlist réécrite la perd."""
    cur, coups = list(actuel), []
    for i, uri in enumerate(cible):
        if cur[i] == uri:
            continue
        j, n = cur.index(uri, i), 1
        while n < 100 and j + n < len(cur) and cur[j + n] == cible[i + n]:
            n += 1
        cur[i:i] = [cur.pop(j) for _ in range(n)]
        coups.append((j, i, n))
    return coups


def dates_ajout(items):
    """Pour chaque titre, la date à laquelle le script l'a ajouté (état « ajouté le … »), "" si inconnue."""
    ajoutes = [v for v in lire_json(ETAT, {"albums": {}})["albums"].values() if v["statut"].startswith("ajouté")]
    quand = lambda v: v["statut"][len("ajouté le "):][:10]
    par_album = {v["spotify"]: quand(v) for v in ajoutes if v.get("spotify")}
    blocs = {(norm(v["artiste"]), base(v["nom"])): quand(v) for v in ajoutes if not v.get("spotify")}

    def date(t):
        if t["album"].get("id") in par_album:
            return par_album[t["album"]["id"]]
        return max((blocs.get((norm(a["name"]), base(n)), "") for a in t.get("artists") or []
                    for n in (t["album"]["name"], t["name"])), default="")

    return [date(t) for t in items]


def ranger(ecrire=True, archives=False, poids=False):
    """Remet la playlist en ordre : date de sortie décroissante, ordre des pistes de l'album conservé,
    et un seul exemplaire de chaque titre (artiste principal, titre de base). En cas de doublon, on garde la version
    d'un album plutôt que celle d'un single, puis la plus ancienne : une édition augmentée (Rolling Stones « Foreign
    Tongues, Loose Lips », trilogie d'Ellie Goulding) ne garde que ses titres nouveaux. À date de sortie égale,
    le dernier ajouté passe en tête. N'agit que par retraits et déplacements : la date d'ajout Spotify est conservée ; copie de l'ordre d'avant dans .cache/sorties/avant-rangement.json.
    `archives` (--archives, avec --ranger seulement) : retire aussi les titres d'un artiste disparu / d'un groupe séparé
    (MusicBrainz, même règle que le tri : fin plus de 12 mois avant la sortie) et les note écartés dans l'état. Jamais
    appelé par le passage hebdomadaire : ce qui est ajouté à la main reste respecté.
    `poids` (--poids, avec --ranger seulement) : retire les titres ajoutés par le script (albums notés « ajouté le … » dans l'état,
    singles et feats du top 100) dont l'artiste porteur ne fait plus partie de la liste (likes pondérés, top 100 en sommeil).
    Ne touche jamais à un titre absent de l'état (ajouté à la main). Avec `ecrire`, les entrées d'état de ces albums sont
    supprimées (copie dans .cache/sorties/avant-poids-etat.json) : rien n'est noté « écarté », un artiste qui remonte revient."""
    items = [sp.titre_de(el) for el in sp.pages(f"playlists/{PID}/items?limit=100")]
    if not all(t and t.get("uri") for t in items):
        print("Rangement : sauté, un élément sans URI dans la playlist (positions non fiables)", flush=True)
        return
    avant = [t["uri"] for t in items]
    if poids:
        A = liste_des_artistes()
        ids_sp, noms_liste = A["ids_sp"], {norm(A["noms"][i]) for i in A["ids_sp"]}
        etat = lire_json(ETAT, {"dernier_passage": None, "albums": {}})
        ajoutes = {k: v for k, v in etat["albums"].items() if v["statut"].startswith("ajouté")}
        par_album = {v["spotify"]: (k, v) for k, v in ajoutes.items() if v.get("spotify")}
        blocs = defaultdict(list)   # artiste porteur normalisé -> [(clé d'état, entrée)] : singles, EP et feats du top 100
        for k, v in ajoutes.items():
            if v.get("top100") and not v.get("spotify"):
                blocs[norm(v["artiste"])].append((k, v))
        restants, retires, cles = [], defaultdict(list), set()
        for t in items:
            ids_t = {a["id"] for a in t["artists"]}
            ids_alb = {a["id"] for a in t["album"]["artists"]}
            noms_t = {norm(a["name"]) for a in t["artists"]}
            lien = par_album.get(t["album"]["id"])   # album ajouté par le script
            if lien:
                ok = bool((ids_alb | ids_t) & ids_sp) or norm(lien[1]["artiste"]) in noms_liste
                reference = [lien]
            else:   # titre d'un bloc du top 100 : l'artiste porteur de l'état crédité sur le titre, et même album ou même titre
                reference = [(k, v) for n in noms_t for k, v in blocs.get(n, [])
                             if base(v["nom"]) in (base(t["album"]["name"]), base(t["name"]))]
                ok = not reference or bool(ids_t & ids_sp) or any(norm(v["artiste"]) in noms_liste for _, v in reference)
            if ok:
                restants.append(t)
            else:
                retires[t["album"]["id"]].append(t)
                cles |= {k for k, _ in reference}
        print(f"Poids : {len(items) - len(restants)} titre(s) de {len(retires)} album(s) / sortie(s) dont l'artiste porteur n'est plus "
              f"dans la liste ({len(A['ids_sp'])} artistes)", flush=True)
        for ts in sorted(retires.values(), key=lambda ts: ts[0]["album"].get("release_date") or "", reverse=True):
            t0 = ts[0]
            print(f"  × {', '.join(a['name'] for a in t0['album']['artists'])} — {t0['album']['name']} "
                  f"({t0['album'].get('release_date')}, {len(ts)} titre(s), {t0['album'].get('album_type')})", flush=True)
        items = restants
        if ecrire and cles:
            ecrire_json(CACHE / "avant-poids-etat.json", etat)
            for k in cles:
                etat["albums"].pop(k, None)
            ecrire_json(ETAT, etat)
    if archives:
        etat = lire_json(ETAT, {"dernier_passage": None, "albums": {}})
        motifs, restants = {}, []
        for t in items:
            a0 = (t.get("artists") or [{}])[0]
            m = motif_archives(a0["id"], a0["name"], t["album"].get("release_date") or "") if a0.get("id") else None
            if m:
                motifs[t["uri"]] = m
                etat["albums"][f"sp:{t['id']}"] = {"statut": f"écarté : {m}", "nom": t["name"], "date": t["album"].get("release_date"),
                                                   "artiste": a0["name"], "album": t["album"]["name"]}
                print(f"  × {a0['name']} — {t['name']} (« {t['album']['name']} », {t['album'].get('release_date')}) : {m}", flush=True)
            else:
                restants.append(t)
        print(f"Archives : {len(motifs)} titre(s) d'artistes disparus / groupes séparés à retirer sur {len(items)} "
              f"({MB_APPELS[0]} appels MusicBrainz)", flush=True)
        items = restants
        if ecrire:
            ecrire_json(ETAT, etat)
    garde = {}
    for i, t in enumerate(items):
        cle = (norm(t["artists"][0]["name"]) if t.get("artists") else "", base(t["name"]))
        rang = (t["album"].get("album_type") != "album", t["album"].get("release_date") or "9999", i)
        if cle not in garde or rang < garde[cle][0]:
            garde[cle] = (rang, t["album"].get("id"))
    # Dans un même album, des titres homonymes sont voulus (versions acoustiques de Tigercub) : on ne départage
    # qu'entre albums différents
    gardes = {i for i, t in enumerate(items)
              if garde[(norm(t["artists"][0]["name"]) if t.get("artists") else "", base(t["name"]))][1] == t["album"].get("id")}
    vus_uri, ordre = set(), []
    for i, t in enumerate(items):
        if i in gardes and t["uri"] not in vus_uri:
            vus_uri.add(t["uri"])
            ordre.append((i, t))
    # Tri stable : date de sortie décroissante, puis dernier ajout d'abord, puis l'album groupé dans l'ordre de ses pistes
    ajout = dates_ajout(items)
    par_alb = {}   # une seule date par album, sinon un album partiellement connu de l'état serait coupé en deux
    for t, d in zip(items, ajout):
        par_alb[t["album"].get("id")] = max(d, par_alb.get(t["album"].get("id"), ""))
    ajout = [par_alb[t["album"].get("id")] for t in items]
    recent = {a: -rang for rang, a in enumerate(sorted(set(ajout)))}
    ordre.sort(key=lambda x: (-int(re.sub(r"\D", "", (x[1]["album"].get("release_date") or "0").ljust(10, "0")[:10]) or 0),
                              recent[ajout[x[0]]], x[1]["album"].get("id") or "", x[1].get("disc_number", 1), x[1].get("track_number", 0), x[0]))
    uris = [t["uri"] for _, t in ordre]
    n_doublons = len(items) - len(uris)
    print(f"Rangement : {len(items)} titres, {n_doublons} doublon(s) retiré(s), "
          f"{'ordre déjà bon' if uris == avant else 'ordre corrigé'}", flush=True)
    if uris == avant or not ecrire:
        return
    ecrire_json(CACHE / "avant-rangement.json", avant)
    compte = Counter(avant)
    gardees = set(uris)
    # DELETE retire toutes les occurrences d'une URI : un titre présent deux fois à l'identique est remis ensuite
    retraits = [u for u in compte if u not in gardees or compte[u] > 1]
    for i in range(0, len(retraits), 100):
        sp.requete("DELETE", f"playlists/{PID}/items", {"items": [{"uri": u} for u in retraits[i:i + 100]]})
    actuel = [u for u in avant if u not in set(retraits)]
    remis = [u for u in retraits if u in gardees]
    for i in range(0, len(remis), 100):
        sp.requete("POST", f"playlists/{PID}/items", {"uris": remis[i:i + 100]})
    coups = deplacements(actuel + remis, uris)
    for debut, devant, n in coups:
        sp.requete("PUT", f"playlists/{PID}/items", {"range_start": debut, "insert_before": devant, "range_length": n})
    print(f"  {len(retraits)} URI retirée(s), {len(coups)} déplacement(s)", flush=True)


if __name__ == "__main__":
    try:
        if ARGS.ranger:
            ranger(ECRIRE, ARGS.archives, ARGS.poids)
            print(f"Appels Spotify : {SP_APPELS[0]}   Appels stats.fm : {SF_APPELS[0]}   Appels MusicBrainz : {MB_APPELS[0]}")
            sys.exit(0)
        main()
        if ECRIRE:
            ranger()
    except (sp.SpotifyErreur, RuntimeError, urllib.error.URLError) as e:
        sys.exit(f"ÉCHEC : {e}")
