**English** | [Français](README.fr.md)

# Sorties Spotify

**A new-releases Spotify playlist that updates itself with the new albums of the artists I listen to, and forgets the ones older than 6 months.** An albums-only "Release Radar": no EPs, singles, reissues, live albums or compilations.

Every week, the script looks for the albums my artists released since its last run, adds them to the top of my "Sorties (6 mois)" playlist (French for "Releases (6 months)"), newest first, and removes those released more than 6 months ago. The result: I open the playlist and find what came out recently, without tracking anything by hand.

## Why

I used [Spotify Release List](https://github.com/jakubito/spotify-release-list): you set your filters, export the releases to a playlist, and have to do it all over again every time. I wanted the same thing without thinking about it, with the same filters and a sliding window: an album enters the playlist when it comes out and leaves it six months later.

## What it does

One run, in order:

1. Gathers my artists (see below).
2. For each one, reads their discography on Deezer and keeps the albums released since the last run (minus 21 days, because some releases are indexed late).
3. Drops whatever is not a real album (see "What gets filtered out").
4. Finds each kept album on Spotify and adds its tracks to the top of the playlist.
5. Removes from the playlist the tracks of albums released more than 183 days ago.

What I add or remove by hand is respected: every album seen (added, dropped or already there) is recorded in a small state file, and an album I removed by hand never comes back. Without the `--ecrire` option ("write"), the script only does a dry run: it lists what it would add and what it would drop, without writing anything.

## Where the artists come from

Four sources, merged without duplicates:

- the artists I follow on Spotify;
- the artists of the albums saved in my library;
- the artists of whom I liked at least 3 tracks;
- my 200 most-played artists on [stats.fm](https://stats.fm) (optional: just give the username of a public profile).

## What gets filtered out

I only want music albums, not the noise around them:

- EPs and singles (fewer than 7 tracks);
- compilations and various artists;
- reissues: remasters, anniversary editions, deluxe editions released long after the original, "best of" albums, and albums where half of the tracks are more than two years old;
- live albums, remixes and instrumental versions;
- film, TV and video game soundtracks;
- children's music (Deezer genre and label, words in the title);
- duplicates within the window: if an album also comes out as a deluxe edition a day apart, only the plain version is kept;
- a blacklist of artists I never want to see: either a playlist whose artists are all excluded, or a `sorties-exclusions.txt` file, one name per line.

The rules are regular expressions and thresholds at the top of `sorties.py`: change them by hand.

## Why Deezer for discographies

Spotify can list an artist's albums, but a developer app in "development mode" has the `/artists/{id}/albums` route capped at a very low daily quota: after fewer than 100 calls, it answers 429 with a 24-hour wait. With several hundred artists, that is unusable.

So discographies are read from the public [Deezer](https://developers.deezer.com/api) API, which needs no key. Spotify is only used to read my lists (followed artists, saved albums, liked tracks, playlist), to find each kept album and to write to the playlist. An album kept on Deezer is only added if it exists as an album by the same artist on Spotify, within seven days of the same date: otherwise it is a single for Spotify, or a namesake.

## Installation

You need Python 3.9 or newer. The script only uses the standard library: nothing to install.

1. Get the repository:

   ```bash
   git clone https://github.com/ThomasHMD/sorties-spotify
   cd sorties-spotify
   ```

2. Create an app on the [Spotify developer dashboard](https://developer.spotify.com/dashboard). As redirect URI, use `http://127.0.0.1:8888/callback`. In development mode, add your own Spotify account to the app's users.

3. Create an empty playlist in Spotify (the script adds tracks at the top and removes the oldest ones: keep nothing else in it) and note its ID or link.

4. Copy `.env.example` to `.env` and fill in `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` and `SORTIES_PLAYLIST`.

5. Get the refresh token with the required permissions (read followed artists, library and playlists, write to playlists):

   ```bash
   python3 autoriser.py
   ```

   The browser opens, you accept, and `SPOTIFY_REFRESH_TOKEN` is written to `.env`. If the script ever answers `invalid_grant`, the token has expired: run this command again.

Settings, through `.env` or a command-line argument:

| Variable | Argument | Role |
|---|---|---|
| `SORTIES_PLAYLIST` | `--playlist` | the playlist to keep up to date (ID or link), required |
| `SORTIES_EXCLUSION_PLAYLIST` | `--exclusion` | a playlist whose artists are always excluded (optional) |
| `STATSFM_USER` | `--statsfm` | stats.fm username whose top 200 is added to the artists (optional) |
| `DEPUIS` | `--depuis AAAA-MM-JJ` | start of the window (YYYY-MM-DD), required on the first run |

For the artist blacklist, copy `sorties-exclusions.exemple.txt` to `sorties-exclusions.txt`.

## Usage

On the first run, the script does not know how far back to go: give it a start date. Anything released before it is ignored.

```bash
python3 sorties.py --depuis AAAA-MM-JJ            # dry run: lists, writes nothing
python3 sorties.py --depuis AAAA-MM-JJ --ecrire   # adds for real
```

After that, no date needed: the script starts again 21 days before its last run.

```bash
python3 sorties.py --ecrire
```

The first run is long (one Deezer request per artist, at the allowed rate); the next ones reuse the caches. State and caches are written next to the script (`.sorties-etat.json` and `.cache/`).

To run it every Saturday morning with cron:

```cron
0 9 * * 6  cd /path/to/sorties-spotify && python3 sorties.py --ecrire
```

## Limits

- A release Deezer has not indexed yet only arrives on the next run (hence the 21-day look-back).
- The filters are heuristics: an album can slip through, or be dropped by mistake. Each run's report lists everything that was dropped, with the reason.
- Albums are added one at a time, with a pause between calls so that Spotify does not lock the app. If the API answers with a very long wait, the script stops instead of insisting.

## Inspired by

- [Spotify Release List](https://github.com/jakubito/spotify-release-list): the tool I used by hand, with its artist settings (followed, saved albums, liked tracks) and release types.
- [specter-releases](https://github.com/statsfm/specter-releases): tracking the releases of my favourite artists, on the stats.fm side.

What this project adds: everything is automatic and weekly, the filters also drop reissues, live albums, soundtracks and children's music, and the playlist keeps a 6-month sliding window instead of growing forever.

## License

MIT, see [`LICENSE`](./LICENSE).

## Disclaimer

Independent project, **not affiliated** with Spotify, Deezer or stats.fm. "Spotify", "Deezer" and "stats.fm" are trademarks of their respective owners.

This repository redistributes no content from these services: it reads their APIs with your own account and writes to your own playlist. Respect their terms of use. Use at your own risk.
