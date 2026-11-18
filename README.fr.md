[English](README.md) | **Français**

# Sorties Spotify

**Une playlist Spotify des nouveautés qui se met à jour toute seule avec les nouveaux albums des artistes que j'écoute, et qui oublie ceux de plus de 6 mois.** Un « Release Radar » d'albums seulement, sans EP, singles, rééditions, lives ni compilations.

Chaque semaine, le script cherche les albums sortis depuis son dernier passage chez mes artistes, les ajoute en haut de ma playlist « Sorties (6 mois) », le plus récent en premier, et retire ceux sortis il y a plus de 6 mois. Résultat : j'ouvre la playlist et j'y trouve ce qui est sorti récemment, sans rien suivre à la main.

## Pourquoi

J'utilisais [Spotify Release List](https://github.com/jakubito/spotify-release-list) : on règle les filtres, on exporte les sorties dans une playlist, et il faut recommencer à chaque fois. Je voulais la même chose sans y penser, avec les mêmes filtres et une fenêtre qui glisse : un album entre dans la playlist à sa sortie et en sort six mois après.

## Ce que ça fait

Un passage, dans l'ordre :

1. Rassemble mes artistes (voir plus bas).
2. Pour chacun, lit sa discographie sur Deezer et garde les albums sortis depuis le dernier passage (moins 21 jours, car certaines sorties sont indexées en retard).
3. Écarte ce qui n'est pas un vrai album (voir « Ce qui est filtré »).
4. Retrouve chaque album retenu sur Spotify et ajoute ses titres au début de la playlist.
5. Retire de la playlist les titres des albums sortis il y a plus de 183 jours.

Ce que j'ajoute ou retire à la main est respecté : chaque album vu (ajouté, écarté ou déjà présent) est noté dans un petit fichier d'état, et un album que j'ai retiré à la main ne revient jamais. Sans l'option `--ecrire`, le script ne fait qu'un essai à blanc : il liste ce qu'il ajouterait et ce qu'il écarterait, sans rien écrire.

## D'où viennent les artistes

Quatre sources, réunies sans doublon :

- les artistes que je suis sur Spotify ;
- les artistes des albums que j'ai enregistrés dans ma bibliothèque ;
- les artistes dont j'ai aimé au moins 3 titres ;
- mes 200 artistes les plus écoutés sur [stats.fm](https://stats.fm) (facultatif : il suffit d'indiquer un pseudo de profil public).

## Ce qui est filtré

Je ne veux que des albums de musique, pas le bruit autour :

- les EP et les singles (moins de 7 titres) ;
- les compilations et les artistes divers ;
- les rééditions : remasters, anniversaires, éditions deluxe sorties longtemps après l'original, « best of », et les albums dont la moitié des titres date de plus de deux ans ;
- les lives, les remixes et les versions instrumentales ;
- les bandes originales de films, séries et jeux ;
- la musique pour enfants (genre et label Deezer, mots du titre) ;
- les doublons dans la fenêtre : si un album sort aussi en version deluxe à un jour d'écart, seule la version sans mention est gardée ;
- une liste noire d'artistes que je ne veux jamais voir : soit une playlist dont tous les artistes sont exclus, soit un fichier `sorties-exclusions.txt`, un nom par ligne.

Les règles sont des expressions régulières et des seuils en tête de `sorties.py` : on les change à la main.

## Pourquoi Deezer pour les discographies

Spotify sait lister les albums d'un artiste, mais l'application d'un développeur en « development mode » plafonne la route `/artists/{id}/albums` à un quota journalier très bas : après moins de 100 appels, elle répond 429 avec une attente de 24 heures. Avec plusieurs centaines d'artistes, c'est inutilisable.

Les discographies sont donc lues sur l'API publique de [Deezer](https://developers.deezer.com/api), sans clé. Spotify ne sert qu'à lire mes listes (artistes suivis, albums enregistrés, titres aimés, playlist), à retrouver chaque album retenu et à écrire dans la playlist. Un album retenu sur Deezer n'est ajouté que s'il existe comme album du même artiste sur Spotify, à sept jours de date près : sinon c'est un single pour Spotify, ou un homonyme.

## Installation

Il faut Python 3.9 ou plus récent. Le script n'utilise que la bibliothèque standard : rien à installer.

1. Récupère le dépôt :

   ```bash
   git clone https://github.com/ThomasHMD/sorties-spotify
   cd sorties-spotify
   ```

2. Crée une application sur le [tableau de bord développeur Spotify](https://developer.spotify.com/dashboard). Comme redirect URI, mets `http://127.0.0.1:8888/callback`. En development mode, ajoute ton propre compte Spotify dans les utilisateurs de l'application.

3. Crée une playlist vide dans Spotify (le script y ajoute des titres en haut et en retire les plus anciens : n'y garde rien d'autre) et note son identifiant ou son lien.

4. Copie `.env.example` en `.env` et remplis `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` et `SORTIES_PLAYLIST`.

5. Obtiens le refresh token avec les droits nécessaires (lecture des artistes suivis, de la bibliothèque et des playlists, écriture dans les playlists) :

   ```bash
   python3 autoriser.py
   ```

   Le navigateur s'ouvre, tu acceptes, et `SPOTIFY_REFRESH_TOKEN` est écrit dans le `.env`. Si le script répond un jour `invalid_grant`, le jeton a expiré : relance cette commande.

Réglages, par le `.env` ou par un argument de la ligne de commande :

| Variable | Argument | Rôle |
|---|---|---|
| `SORTIES_PLAYLIST` | `--playlist` | la playlist à tenir à jour (identifiant ou lien), obligatoire |
| `SORTIES_EXCLUSION_PLAYLIST` | `--exclusion` | une playlist dont les artistes sont toujours exclus (facultatif) |
| `STATSFM_USER` | `--statsfm` | pseudo stats.fm dont le top 200 s'ajoute aux artistes (facultatif) |
| `DEPUIS` | `--depuis AAAA-MM-JJ` | début de la fenêtre, obligatoire au premier passage |

Pour la liste noire d'artistes, copie `sorties-exclusions.exemple.txt` en `sorties-exclusions.txt`.

## Utilisation

Au premier passage, le script ne sait pas jusqu'où remonter : donne-lui une date de départ. Ce qui est sorti avant ne sera pas traité.

```bash
python3 sorties.py --depuis AAAA-MM-JJ            # essai à blanc : liste, n'écrit rien
python3 sorties.py --depuis AAAA-MM-JJ --ecrire   # ajoute pour de vrai
```

Ensuite, plus besoin de date : le script reprend 21 jours avant son dernier passage.

```bash
python3 sorties.py --ecrire
```

Le premier passage est long (une requête Deezer par artiste, au débit autorisé) ; les suivants réutilisent les caches. L'état et les caches sont écrits à côté du script (`.sorties-etat.json` et `.cache/`).

Pour l'automatiser chaque samedi matin avec cron :

```cron
0 9 * * 6  cd /chemin/vers/sorties-spotify && python3 sorties.py --ecrire
```

## Limites

- Une sortie que Deezer n'a pas encore indexée n'arrive qu'au passage suivant (d'où le recul de 21 jours).
- Les filtres sont des heuristiques : un album peut passer à tort, ou être écarté à tort. Le compte rendu de chaque passage liste tout ce qui est écarté, avec son motif.
- L'ajout se fait album par album, avec une pause entre les appels pour ne pas faire verrouiller l'application par Spotify. Si l'API répond avec une très longue attente, le script s'arrête au lieu d'insister.

## Inspiré de

- [Spotify Release List](https://github.com/jakubito/spotify-release-list) : l'outil que j'utilisais à la main, avec ses réglages d'artistes (suivis, albums enregistrés, titres aimés) et de types de sorties.
- [specter-releases](https://github.com/statsfm/specter-releases) : le suivi des sorties de mes artistes préférés, côté stats.fm.

Ce que ce projet ajoute : tout est automatique et hebdomadaire, les filtres écartent aussi les rééditions, lives, BO et la musique pour enfants, et la playlist garde une fenêtre glissante de 6 mois au lieu de grossir sans fin.

## Licence

MIT, voir [`LICENSE`](./LICENSE).

## Disclaimer

Projet indépendant, **non affilié** à Spotify, Deezer ni stats.fm. Les marques « Spotify », « Deezer » et « stats.fm » appartiennent à leurs propriétaires respectifs.

Ce dépôt ne redistribue aucun contenu de ces services : il lit leurs API avec ton propre compte et écrit dans ta propre playlist. Respecte leurs conditions d'utilisation. Usage à tes propres risques.
