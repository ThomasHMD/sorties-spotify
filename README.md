**English** | [Français](README.fr.md)

# Sorties Spotify

**A new-releases Spotify playlist that updates itself with the new albums of the artists I listen to, and forgets the ones older than 6 months.** A self-updating "Release Radar": albums for most artists, plus singles, EPs and features for my 100 most-played ones, and no reissues, live albums or compilations.

Every week, the script looks at everything my artists released in the last 183 days, adds what is missing to my "Sorties (6 mois)" playlist (French for "Releases (6 months)"), each release at its place by release date, and removes albums released more than 6 months ago. At the end of a write run it tidies the playlist: newest first, each track only once. The result: I open the playlist and find what came out recently, without tracking anything by hand.

## Why

I used [Spotify Release List](https://github.com/jakubito/spotify-release-list): you set your filters, export the releases to a playlist, and have to do it all over again every time. I wanted the same thing without thinking about it, with the same filters and a sliding window: an album enters the playlist when it comes out and leaves it six months later.

## What it does

One run, in order:

1. Gathers my artists (see below).
2. For each one, reads their discography on Deezer and keeps the releases of the last 183 days. Releases already seen are not processed again, so a weekly run stays light.
3. Drops whatever does not qualify (see "What gets filtered out").
4. Finds each kept release on Spotify and inserts its tracks at the place given by its release date, newest on top.
5. Removes from the playlist the tracks of albums released more than 183 days ago.
6. Tidies the playlist (write runs only): release date descending (on the same date, the latest addition first), album track order kept, and a single copy of each track. It only removes and moves tracks, never rewrites the playlist, so Spotify's "Date added" column stays accurate. When the same track sits on a single and on an album, the album wins, then the oldest release. `python3 sorties.py --ranger --ecrire` does only this step.

What I add or remove by hand is respected: every album seen (added, dropped or already there) is recorded in a small state file, and an album I removed by hand never comes back. Without the `--ecrire` option ("write"), the script only does a dry run: it lists what it would add and what it would drop, without writing anything.

## Where the artists come from

Four sources, merged without duplicates:

- the artists I follow on Spotify;
- the artists of the albums saved in my library;
- the artists whose liked tracks weigh enough: a like loses half its weight every 2 years, and counts double when the album has at least 2 likes from that artist within 2 years of its release; an artist comes in at a total of 2;
- my 200 most-played artists on [stats.fm](https://stats.fm), lifetime (optional: just give the username of a public profile).

The first 100 of that stats.fm top (the number is a setting) get more than albums: their singles, their EPs and their features too, including the single track of a feature on another artist's album (never the whole album). Those releases are matched to Spotify by ISRC, and the Spotify ID of the top artist must be among the artists credited on the track, which protects against namesakes. An artist of that top with no stream at all in the last 36 months drops out of the list (unless I follow them and have liked one of their tracks), and the top fills up with the next ones.

## What gets filtered out

I only want music albums, not the noise around them:

- EPs and singles (fewer than 7 tracks), except for the top artists above;
- compilations and various artists;
- reissues: remasters, anniversary editions, deluxe editions released long after the original, "best of" albums, and albums where half of the tracks are more than two years old;
- live albums, remixes and instrumental versions;
- artists who have passed away and bands that split up: a release is dropped when MusicBrainz gives an end date for the artist more than 12 months before the release (reissues of old catalogue slip past the old-tracks filter, their tracks carrying a recent ISRC). Less than 12 months: a recent posthumous release, kept. No end date, artist unknown to MusicBrainz or service down: nothing is dropped;
- archive takes and outtakes ("take 3", "work tape", "demo", "outtake");
- film, TV and video game soundtracks;
- children's music (Deezer genre and label, words in the title);
- duplicates within the window: if an album also comes out as a deluxe edition a day apart, only the plain version is kept;
- a blacklist of artists I never want to see: either a playlist whose artists are all excluded, or a `sorties-exclusions.txt` file, one name per line.

If MusicBrainz still lists a reunited band as split up (the reunion was never recorded there), add its name to `sorties-reformes.txt` (one name per line, `#` for comments; model: `sorties-reformes.exemple.txt`): that artist is never treated as split up or deceased. Artists are looked up by their Spotify link, then by exact name, at one request per second; answers are cached in `.cache/sorties/musicbrainz.json` (living artists are checked again every 90 days).

The rules are regular expressions and thresholds at the top of `sorties.py`: change them by hand.

## Why Deezer for discographies

Spotify can list an artist's albums, but a developer app in "development mode" has the `/artists/{id}/albums` route capped at a very low daily quota: after fewer than 100 calls, it answers 429 with a 24-hour wait. With several hundred artists, that is unusable.

So discographies are read from the public [Deezer](https://developers.deezer.com/api) API, which needs no key. Spotify is only used to read my lists (followed artists, saved albums, liked tracks, playlist), to find each kept album and to write to the playlist. An album kept on Deezer is only added if it exists as an album by the same artist on Spotify, within 35 days of the same date: otherwise it is a single for Spotify, or a namesake.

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
| `STATSFM_TOP_PRIORITE` | `--top N` | how many of the first stats.fm artists also get singles, EPs and features, 0 to 200 (default 100) |
| `DEPUIS` | `--depuis AAAA-MM-JJ` | another start for the window (YYYY-MM-DD), optional: the default is the last 183 days |
| | `--ranger` | only tidy the playlist, without looking for releases |
| | `--archives` | with `--ranger`: also remove the tracks of deceased artists and split bands already in the playlist |

For the artist blacklist, copy `sorties-exclusions.exemple.txt` to `sorties-exclusions.txt`.

## Usage

No date needed: every run covers the last 183 days.

```bash
python3 sorties.py            # dry run: lists what it would add, drop and tidy, writes nothing
python3 sorties.py --ecrire   # adds, removes and tidies for real
```

To tidy the playlist only (order by release date, no duplicate tracks):

```bash
python3 sorties.py --ranger --ecrire   # without --ecrire: dry run
```

To also remove, from the playlist as it is now, the tracks of deceased artists and split bands (dry run first):

```bash
python3 sorties.py --ranger --archives   # add --ecrire to write
```

To cover another period, give a start date with `--depuis AAAA-MM-JJ`.

The first run is long (one Deezer request per artist, at the allowed rate); the next ones reuse the caches. State and caches are written next to the script (`.sorties-etat.json` and `.cache/`).

To run it every Saturday morning with cron:

```cron
0 9 * * 6  cd /path/to/sorties-spotify && python3 sorties.py --ecrire
```

## Limits

- A release Deezer has not indexed yet only arrives on a later run (each run re-reads the whole 183-day window).
- The filters are heuristics: an album can slip through, or be dropped by mistake. Each run's report lists everything that was dropped, with the reason.
- Albums are added one at a time, with a pause between calls so that Spotify does not lock the app. If the API answers with a very long wait, the script stops instead of insisting.

## Inspired by

- [Spotify Release List](https://github.com/jakubito/spotify-release-list): the tool I used by hand, with its artist settings (followed, saved albums, liked tracks) and release types.
- [specter-releases](https://github.com/statsfm/specter-releases): tracking the releases of my favourite artists, on the stats.fm side.

What this project adds: everything is automatic and weekly, the filters also drop reissues, live albums, soundtracks and children's music, the most-played artists also get their singles, EPs and features, and the playlist keeps a 6-month sliding window, always sorted by date, instead of growing forever.

## License

MIT, see [`LICENSE`](./LICENSE).

## Disclaimer

Independent project, **not affiliated** with Spotify, Deezer or stats.fm. "Spotify", "Deezer" and "stats.fm" are trademarks of their respective owners.

This repository redistributes no content from these services: it reads their APIs with your own account and writes to your own playlist. Respect their terms of use. Use at your own risk.
