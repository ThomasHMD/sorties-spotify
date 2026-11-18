#!/usr/bin/env python3
"""autoriser.py : obtient le refresh token Spotify avec les droits dont sorties.py a besoin.

Prérequis : SPOTIFY_CLIENT_ID et SPOTIFY_CLIENT_SECRET dans le .env (ou l'environnement), et l'adresse
http://127.0.0.1:8888/callback déclarée comme « Redirect URI » dans les réglages de l'application Spotify.

    python3 autoriser.py

Ouvre le navigateur, tu cliques « Accepter », et SPOTIFY_REFRESH_TOKEN est écrit dans le .env à côté du script.
"""
import base64
import http.server
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

import env

ACCOUNTS = "https://accounts.spotify.com"
REDIRECT_URI = "http://127.0.0.1:8888/callback"
SCOPES = ("playlist-read-private playlist-modify-private playlist-modify-public "
          "user-follow-read user-library-read")
ENV = Path(__file__).resolve().parent / ".env"
ATTENTE = 240   # secondes pour cliquer


def ecrire_cle(nom, valeur):
    lignes = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
    nouvelle = f"{nom}={valeur}"
    for i, l in enumerate(lignes):
        if re.match(rf"\s*{re.escape(nom)}\s*=", l):
            lignes[i] = nouvelle
            break
    else:
        lignes.append(nouvelle)
    ENV.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    os.chmod(ENV, 0o600)


def main():
    env.charger()
    try:
        cid, secret = env.exiger("SPOTIFY_CLIENT_ID"), env.exiger("SPOTIFY_CLIENT_SECRET")
    except RuntimeError as e:
        sys.exit(f"ÉCHEC : {e}")
    url = f"{ACCOUNTS}/authorize?" + urllib.parse.urlencode({
        "client_id": cid, "response_type": "code", "redirect_uri": REDIRECT_URI, "scope": SCOPES})
    recu = {}

    class Reponse(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if "code" in q:
                recu["code"] = q["code"][0]
            self.send_response(200 if "code" in q else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<p>Autorisation reçue, tu peux fermer cet onglet.</p>".encode())

        def log_message(self, *a):
            pass

    serveur = http.server.HTTPServer(("127.0.0.1", 8888), Reponse)
    serveur.timeout = 1
    print(f"Ouverture du navigateur. Si rien ne s'ouvre, copie ce lien :\n{url}\n", flush=True)
    webbrowser.open(url)
    for _ in range(ATTENTE):
        serveur.handle_request()
        if "code" in recu:
            break
    serveur.server_close()
    if "code" not in recu:
        sys.exit(f"ÉCHEC : aucune autorisation reçue en {ATTENTE} secondes.")
    req = urllib.request.Request(f"{ACCOUNTS}/api/token", method="POST", headers={
        "Authorization": "Basic " + base64.b64encode(f"{cid}:{secret}".encode()).decode(),
        "Content-Type": "application/x-www-form-urlencoded"},
        data=urllib.parse.urlencode({"grant_type": "authorization_code", "code": recu["code"],
                                     "redirect_uri": REDIRECT_URI}).encode())
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            rep = json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"ÉCHEC : Spotify a refusé l'échange (HTTP {e.code}) : {e.read()[:200].decode('utf-8', 'replace')}")
    if "refresh_token" not in rep:
        sys.exit("ÉCHEC : pas de refresh token dans la réponse de Spotify.")
    ecrire_cle("SPOTIFY_REFRESH_TOKEN", rep["refresh_token"])
    print(f"SPOTIFY_REFRESH_TOKEN écrit dans {ENV.name} (droits accordés : {rep.get('scope', '?')}).")


if __name__ == "__main__":
    main()
