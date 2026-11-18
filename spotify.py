"""Client Spotify minimal (jeton utilisateur), bibliothèque standard : jeton rafraîchi, débit limité, reprise prudente, pagination.

Clés (variables d'environnement ou `.env` à côté du script) : SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET,
SPOTIFY_REFRESH_TOKEN (obtenu par `autoriser.py`).

Une application en development mode n'a plus `POST /playlists/{id}/tracks` ni `/users/{id}/playlists` (403) : il faut les
routes `POST|PUT /playlists/{id}/items`. `limit` ≤ 10 sur `/artists/{id}/albums` et `/search`.
"""
import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request

import env

API = "https://api.spotify.com/v1"
JETON_URL = "https://accounts.spotify.com/api/token"
ESSAIS = 5
INTERVALLE = 0.25   # ~4 requêtes/s : l'app a déjà été verrouillée 24 h pour excès
ATTENTE_MAX = 120   # au-delà, Retry-After = verrou (ou app bannie) : on s'arrête net
DELAI = 30
REAUTH = "autoriser.py"

_dernier = [0.0]
_jeton = [None]


class SpotifyErreur(RuntimeError):
    pass


class SpotifyVerrou(SpotifyErreur):
    """Retry-After trop long : ne pas insister (quota grillé ou app bannie, voir developer.spotify.com/dashboard)."""


def _dormir(s):
    time.sleep(s)


def _cadence():
    attente = INTERVALLE - (time.monotonic() - _dernier[0])
    if attente > 0:
        _dormir(attente)
    _dernier[0] = time.monotonic()


def _envoyer(req):
    try:
        with urllib.request.urlopen(req, timeout=DELAI) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def jeton(force=False):
    """Jeton d'accès utilisateur depuis le refresh token. `invalid_grant` = token expiré : message qui dit quoi faire."""
    if _jeton[0] and not force:
        return _jeton[0]
    auth = base64.b64encode(f'{env.exiger("SPOTIFY_CLIENT_ID")}:{env.exiger("SPOTIFY_CLIENT_SECRET")}'.encode()).decode()
    corps = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": env.exiger("SPOTIFY_REFRESH_TOKEN")}).encode()
    req = urllib.request.Request(JETON_URL, data=corps, method="POST", headers={
        "Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"})
    statut, _, brut = _envoyer(req)
    if statut == 400 and b"invalid_grant" in brut:
        raise SpotifyErreur(f"SPOTIFY_REFRESH_TOKEN expiré (invalid_grant, expiration programmée tous les 6 mois) : "
                            f"relancer {REAUTH} puis mettre le nouveau jeton dans le .env. Ne pas réessayer l'ancien.")
    if statut != 200:
        raise SpotifyErreur(f"Spotify jeton HTTP {statut} : {brut[:200].decode('utf-8', 'replace')}")
    _jeton[0] = json.loads(brut)["access_token"]
    return _jeton[0]


def requete(methode, chemin, corps=None):
    """Appelle l'API (`chemin` relatif à /v1 ou URL complète) et rend le JSON décodé.
    429 : attend Retry-After s'il est ≤ ATTENTE_MAX, sinon SpotifyVerrou. 5xx et réseau : repris pour GET seulement
    (un POST d'ajout rejoué ferait des doublons dans la playlist). 401 : jeton rafraîchi une fois."""
    url = chemin if chemin.startswith("http") else f"{API}/{chemin.lstrip('/')}"
    donnees = json.dumps(corps).encode() if corps is not None else None
    sure = methode.upper() == "GET"
    derniere, rafraichi = None, False
    for essai in range(ESSAIS):
        _cadence()
        req = urllib.request.Request(url, data=donnees, method=methode, headers={
            "Authorization": f"Bearer {jeton()}", "Content-Type": "application/json"})
        try:
            statut, entetes, brut = _envoyer(req)
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if not sure:
                raise SpotifyErreur(f"Spotify : réseau ({e}) sur {methode} {chemin}, non rejoué (à vérifier)") from e
            derniere = f"réseau : {e}"
            _dormir(2 ** essai)
            continue
        if 200 <= statut < 300:
            return json.loads(brut) if brut else {}
        if statut == 401 and not rafraichi:
            jeton(force=True)
            rafraichi = True
            continue
        if statut == 429:
            try:
                attente = float({k.lower(): v for k, v in entetes.items()}.get("retry-after", ""))
            except ValueError:
                attente = 0
            if attente > ATTENTE_MAX:
                raise SpotifyVerrou(f"Spotify 429 Retry-After {int(attente)} s sur {chemin} : arrêt (quota grillé ou app "
                                    "bannie, vérifier developer.spotify.com/dashboard). Ne pas relancer en boucle.")
            derniere = "HTTP 429"
            _dormir(attente if attente > 0 else 2 ** essai)
            continue
        if statut >= 500 and sure:
            derniere = f"HTTP {statut}"
            _dormir(2 ** essai)
            continue
        raise SpotifyErreur(f"Spotify HTTP {statut} sur {methode} {chemin} : {brut[:300].decode('utf-8', 'replace')}")
    raise SpotifyErreur(f"Spotify : {ESSAIS} essais épuisés sur {methode} {chemin} ({derniere})")


def pages(chemin, cle=None):
    """Tous les éléments d'une liste paginée (`items`, ou `d[cle]["items"]` pour /me/following et /search).
    Suit `next` (offset ou curseur)."""
    tout, url = [], chemin
    while url:
        d = requete("GET", url)
        bloc = d[cle] if cle else d
        tout.extend(bloc.get("items", []))
        url = bloc.get("next")
    return tout


def titre_de(element):
    """Le titre d'un élément de playlist (`item` dans la nouvelle API, `track` dans l'ancienne)."""
    return element.get("item") or element.get("track")
