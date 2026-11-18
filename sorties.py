#!/usr/bin/env python3
"""sorties.py : tient à jour une playlist Spotify « Sorties (6 mois) » avec les nouveaux albums de tes artistes.

Chaque passage (prévu une fois par semaine) :
  - ajoute en haut de la playlist les albums sortis depuis le dernier passage, le plus récent d'abord ;
  - retire les albums sortis il y a plus de 6 mois (183 jours).

Artistes : suivis sur Spotify, artistes des albums enregistrés, artistes à au moins 3 titres aimés,
et (facultatif) le top 200 d'un profil stats.fm. Albums seulement : ni EP, ni rééditions, ni lives, ni compilations,
ni BO, ni musique pour enfants, ni artistes exclus.

Sources : Spotify pour tes listes (en cache sur disque) et pour l'écriture ; **Deezer** pour les discographies.
La route Spotify `/artists/{id}/albums` a un plafond journalier très bas en development mode (429 avec Retry-After
de 24 h après moins de 100 appels) : ce script ne l'appelle jamais.

Ce que tu ajoutes ou retires à la main est respecté. Chaque album vu (ajouté, écarté ou déjà présent) est noté dans
l'état, sauvé après chaque album ajouté : un album retiré à la main ne revient jamais.

Usage : python3 sorties.py --depuis AAAA-MM-JJ            # premier passage, essai à blanc : liste, n'écrit rien
        python3 sorties.py --depuis AAAA-MM-JJ --ecrire   # ajoute pour de vrai
        python3 sorties.py --ecrire                       # passages suivants (dernier passage - 21 jours)
Réglages (variables d'environnement, `.env` à côté du script, ou arguments : voir --help) :
SORTIES_PLAYLIST, SORTIES_EXCLUSION_PLAYLIST, STATSFM_USER, DEPUIS.
Écarter un artiste pour toujours : une ligne dans sorties-exclusions.txt (modèle : sorties-exclusions.exemple.txt).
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
from collections import Counter
from pathlib import Path

import env

import spotify as sp  # noqa: E402

HERE = Path(__file__).resolve().parent
def _arguments():
    p = argparse.ArgumentParser(
        description="Tient à jour une playlist Spotify avec les nouveaux albums de tes artistes (essai à blanc sans --ecrire).")
    p.add_argument("--playlist", default=env.lire("SORTIES_PLAYLIST"), metavar="ID_OU_LIEN",
                   help="la playlist à tenir à jour, créée à l'avance (env : SORTIES_PLAYLIST)")
    p.add_argument("--exclusion", default=env.lire("SORTIES_EXCLUSION_PLAYLIST"), metavar="ID_OU_LIEN",
                   help="facultatif : une playlist dont les artistes sont toujours exclus (env : SORTIES_EXCLUSION_PLAYLIST)")
    p.add_argument("--statsfm", default=env.lire("STATSFM_USER"), metavar="PSEUDO",
                   help="facultatif : pseudo stats.fm (profil public) dont le top 200 s'ajoute aux artistes (env : STATSFM_USER)")
    p.add_argument("--depuis", default=env.lire("DEPUIS"), metavar="AAAA-MM-JJ",
                   help="début de la fenêtre ; obligatoire au premier passage (env : DEPUIS)")
    p.add_argument("--ecrire", action="store_true", help="ajoute et retire pour de vrai (sinon : essai à blanc)")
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
MIN_LIKES = 3
MIN_TITRES = 7          # en dessous : EP (Stoned Jesus, 7 titres, était gardé)
ECART_REEDITION = 90    # jours : une édition « deluxe » sortie plus de 90 j après l'originale = réédition
RECUL = 21              # jours re-balayés à chaque passage (sorties indexées en retard)
LIKES_COMPLET = 28      # jours : au-delà, les likes sont relus en entier (prise en compte des « unlike »)
FENETRE = 183           # jours : au-delà, l'album sort de la playlist (« 6 mois »)
TOP_STATSFM = 200       # artistes les plus écoutés (stats.fm, depuis toujours) ajoutés à la source
USER_STATSFM = ARGS.statsfm   # facultatif
VIEUX_TITRES = 2        # ans : un album dont la moitié des titres a un ISRC plus vieux = compilation / réédition
ECRIRE = ARGS.ecrire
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
                          r"\bessentials?\b|\bthe very best\b|\boldies\b|\binstrumentals?\b", re.I)
RE_LIVE = re.compile(r"\blive\b|\bunplugged\b|\ben concert\b|\bin concert\b", re.I)
RE_EDITION = re.compile(r"[(\[][^)\]]*(deluxe|edition|édition|version|bonus|extended)[^)\]]*[)\]]", re.I)
RE_ENFANT = re.compile(r"comptine|berceuse|enfant|\bkids?\b|children|lullab|nursery|kinder|\bb[ée]b[ée]s?\b|"
                       r"petit ours brun|disney|dessin anim|pour apprendre|pour les petits|p'?tits?\b", re.I)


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


# ---------------------------------------------------------------- Listes Spotify de l'utilisateur (en cache)
def likes_spotify():
    """[(track_id, [(artist_id, nom)…])]. Relecture partielle (jusqu'au premier like connu), complète tous les 28 j."""
    p = CACHE / "likes.json"
    c = lire_json(p, {"complet": None, "titres": []})
    complet = not c["complet"] or (datetime.date.today() - datetime.date.fromisoformat(c["complet"])).days > LIKES_COMPLET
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
            nouveaux.append([t["id"], [[a["id"], a["name"]] for a in t.get("artists", []) if a.get("id")]])
        url = None if stop else d.get("next")
    if complet:
        c = {"complet": datetime.date.today().isoformat(), "titres": nouveaux}
    else:
        c["titres"] = nouveaux + c["titres"]
    ecrire_json(p, c)
    return c["titres"]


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
                and jour(a.get("release_date")) and abs((jour(a["release_date"]) - date).days) <= 7]
        if bons:
            bons.sort(key=lambda a: (norm(a["name"]) != norm(titre), abs((jour(a["release_date"]) - date).days)))
            return bons[0]
    return None


def main():
    etat = lire_json(ETAT, {"dernier_passage": None, "albums": {}})
    vus = etat["albums"]
    aujourdhui = datetime.date.today()
    if ARGS.depuis:
        depuis = datetime.date.fromisoformat(ARGS.depuis)
    elif etat["dernier_passage"]:
        depuis = datetime.date.fromisoformat(etat["dernier_passage"]) - datetime.timedelta(days=RECUL)
    else:
        sys.exit("Premier passage : donner --depuis AAAA-MM-JJ (ce qui sort avant ne sera pas traité).")
    print(f"Fenêtre : sorties du {depuis} au {aujourdhui}", flush=True)

    # 1. Ce qui est déjà dans la playlist (y compris ajouté à la main) : jamais reproposé
    present = {}   # (artiste normalisé, titre de base) -> nom
    perimes = []   # titres d'albums sortis il y a plus de FENETRE jours
    for el in sp.pages(f"playlists/{PID}/items?limit=100"):
        t = sp.titre_de(el)
        da = jour((t or {}).get("album", {}).get("release_date"))
        if t and da and (aujourdhui - da).days > FENETRE:
            perimes.append((t["uri"], f"{t['album']['artists'][0]['name']} — {t['album']['name']}"))
        if t and t.get("album"):
            for ar in t["album"]["artists"]:
                present[(norm(ar["name"]), base(t["album"]["name"]))] = t["album"]["name"]
    print(f"[1] playlist : {len(set(present.values()))} albums présents", flush=True)

    # 2. Artistes : suivis ∪ albums enregistrés ∪ ≥ 3 likes (mêmes réglages que Spotify Release List)
    suivis = {a["id"]: a["name"] for a in liste_en_cache("suivis", "me/following?type=artist&limit=50", cle="artists")}
    albums_enr = liste_en_cache("albums", "me/albums?limit=50")
    enr = {ar["id"]: ar["name"] for el in albums_enr for ar in el["album"]["artists"]}
    likes = likes_spotify()
    compte, noms = Counter(), {}
    for _, ars in likes:
        for i, n in ars:
            compte[i] += 1
            noms[i] = n
    likes3 = {i for i, n in compte.items() if n >= MIN_LIKES}
    top = {}
    if USER_STATSFM:
        for off in range(0, TOP_STATSFM, 50):
            with urllib.request.urlopen(urllib.request.Request(
                    f"https://api.stats.fm/api/v1/users/{USER_STATSFM}/top/artists?range=lifetime&limit=50&offset={off}",
                    headers={"User-Agent": "sorties/1.0"}), timeout=30) as r:
                for it in json.loads(r.read()).get("items", []):
                    for i in it["artist"].get("externalIds", {}).get("spotify", [])[:1]:
                        top[i] = it["artist"]["name"]
    noms.update(top)
    noms.update(enr)
    noms.update(suivis)
    ids_sp = set(suivis) | set(enr) | likes3 | set(top)
    print(f"[2] artistes : {len(suivis)} suivis, {len(enr)} d'albums enregistrés, {len(likes3)} à ≥ {MIN_LIKES} likes "
          f"({len(likes)} likes), {len(top)} du top stats.fm → {len(ids_sp)}", flush=True)

    exclus_playlist = set()
    for el in (sp.pages(f"playlists/{EXCLU_PID}/items?limit=100") if EXCLU_PID else []):
        for ar in (sp.titre_de(el) or {}).get("artists", []):
            exclus_playlist.add(norm(ar["name"]))
    noirs = {norm(l.split("#")[0]) for l in (EXCLUSIONS.read_text().splitlines() if EXCLUSIONS.exists() else [])
             if l.split("#")[0].strip()}
    print(f"[2] exclusions : {len(exclus_playlist)} artistes de la playlist d'exclusion, {len(noirs)} dans {EXCLUSIONS.name}", flush=True)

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

    discos, candidats = {}, {}
    for n, dz in enumerate(dz_ids, 1):
        disco = deezer_tout(f"artist/{dz}/albums?limit=100")
        discos[dz] = disco
        for a in disco:
            da = jour(a.get("release_date"))
            if da and depuis <= da <= aujourdhui and a.get("record_type") in ("album", "compile"):
                candidats.setdefault(a["id"], (a, dz))
        if n % 100 == 0:
            print(f"    discographies {n}/{len(dz_ids)}", flush=True)
    print(f"[3] {len(candidats)} albums Deezer dans la fenêtre", flush=True)

    # 4. Tri (les écartés sont notés par id Deezer : jamais repassés)
    ecarts, retenus, deja_la = [], [], []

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
        if norm(nom) in noirs or norm(nom) in exclus_playlist or RE_ENFANT.search(titre):
            ecarter(a, nom, "enfants / liste noire"); continue
        if RE_OST.search(titre):
            ecarter(a, nom, "BO"); continue
        if RE_REMIX.search(titre):
            ecarter(a, nom, "remix"); continue
        if RE_REEDITION.search(titre):
            ecarter(a, nom, "réédition (titre)"); continue
        if RE_LIVE.search(titre):
            ecarter(a, nom, "live (titre)"); continue
        if RE_EDITION.search(titre):
            da, b = jour(a["release_date"]), base(titre)
            orig = [x for x in discos[dz] if x["id"] != a["id"] and base(x["title"]) == b and jour(x.get("release_date"))
                    and (da - jour(x["release_date"])).days > ECART_REEDITION]
            if orig:
                ecarter(a, nom, f"réédition (original du {orig[0]['release_date']})"); continue
        fiche = deezer(f"album/{a['id']}")
        if not fiche:
            ecarter(a, nom, "fiche Deezer introuvable"); continue
        if fiche.get("artist", {}).get("id") != dz:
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

    # 5. Compte rendu
    print(f"\nDéjà dans la playlist, retrouvés : {len(deja_la)}/{len(set(present.values()))}")
    for a, nom in deja_la:
        print(f"  = {a['release_date']}  {nom} — {a['title']}")
    print(f"\n=== {len(ajouts)} album(s) à ajouter ===")
    for a, nom, n in ajouts:
        print(f"  + {a['release_date']}  {nom} — {a['title']} ({n} titres)")
    print(f"\n=== {len(ecarts)} écarté(s) ===")
    for a, nom, motif in sorted(ecarts, key=lambda e: e[0]["release_date"], reverse=True):
        print(f"  - {a['release_date']}  {nom} — {a['title']} : {motif}")
    print(f"\nAppels Deezer : {DZ_APPELS[0]}")

    sortants = sorted({n for _, n in perimes})
    print(f"\n=== {len(sortants)} album(s) de plus de 6 mois à retirer ===")
    for n in sortants:
        print(f"  × {n}")

    if not ECRIRE:
        print("Essai à blanc : rien écrit, état inchangé (--ecrire pour ajouter).")
        return

    # 6. Écriture : un album à la fois, en position 0, du plus ancien au plus récent (le plus récent finit en haut).
    #    État sauvé après chaque album : un échec en route ne laisse pas d'album ajouté sans trace.
    ecrire_json(ETAT, etat)   # les écartés d'abord
    n_ajouts = 0
    for a, nom, _ in reversed(ajouts):
        alb = spotify_album(a["title"], [nom], ids_sp, jour(a["release_date"]))
        if not alb:
            # Pas d'album de CET artiste sur Spotify : single pour Spotify (H JeuneCrack) ou homonyme Deezer (Teebs)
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
        for i in range(0, len(uris), 100):
            sp.requete("POST", f"playlists/{PID}/items", {"uris": uris[i:i + 100], "position": i})
        vus[f"dz:{a['id']}"] = {"statut": f"ajouté le {aujourdhui}", "nom": a["title"], "date": a["release_date"],
                                "artiste": nom, "spotify": alb["id"]}
        ecrire_json(ETAT, etat)
        n_ajouts += 1
        print(f"  ✓ {nom} — {alb['name']} ({len(uris)} titres)", flush=True)
    for i in range(0, len(perimes), 100):
        sp.requete("DELETE", f"playlists/{PID}/items", {"items": [{"uri": u} for u, _ in perimes[i:i + 100]]})
    if perimes:
        print(f"  Retirés : {len(sortants)} album(s) de plus de 6 mois ({len(perimes)} titres)")
    etat["dernier_passage"] = aujourdhui.isoformat()
    ecrire_json(ETAT, etat)
    print(f"Écrit : {n_ajouts} album(s) ajouté(s) en haut de la playlist.")


if __name__ == "__main__":
    try:
        main()
    except (sp.SpotifyErreur, RuntimeError, urllib.error.URLError) as e:
        sys.exit(f"ÉCHEC : {e}")
