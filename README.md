# Vinylocity

A music player for Windows, for people who keep their own collection. For films and shows there is [Cinelocity](https://github.com/Anshuman-Singh-14/cinelocity).

- **Your folders, as they are.** Add as many as you like, on the PC or on external drives. Files aren't touched unless you ask. Songs on a drive that isn't connected stay visible, greyed out. A song you have twice plays from the PC.
- **Tidying, if you want it.** Each folder can stay as it is, be tidied once, or be kept organised. You see every move first, and the last tidy can be undone. Folders can also be merged into one.
- **Favourites.** Liking a song on an external drive offers to keep a copy on the PC, of the song or the whole album.
- **Discover.** Mixes for today, forgotten favourites, songs like this one, and an optional queue that carries on. Every pick says why. All of it is worked out on your PC.
- **Checks.** Finds FLACs that were probably made from MP3s, songs you have twice, albums that could be better, and missing information. A quiet recording can be flagged by mistake.
- **Equaliser.** Ten bands, built-in presets and your own. It can also correct your headphones, with measurements from [AutoEq](https://github.com/jaakkopasanen/AutoEq) or a file for Equalizer APO. Boosts can't distort, and when it is off the sound isn't touched.
- **Moves with the music.** Seven pictures behind the full view (press V), one of them made from the album cover, a cover and lyrics that follow the sound, and a seek bar in the shape of the song. Each part can be turned off, and all of it stays still if Windows is set to show fewer animations.
- **Fullscreen show.** Press F in the full view, or let it start by itself when music plays and nobody has touched the PC for a few minutes.
- **Crossfade and sleep timer.** Songs can overlap by up to 12 seconds, but an album played in order is left as it was made. The sleep timer fades out over the last 30 seconds.
- **Also:** smart playlists, listening stats, lyrics, a theme from the album cover, media keys, and a mini player (make the window small, or use its button).
- **Soulseek is optional** and off. Adding it downloads [slskd](https://github.com/slskd/slskd), a separate program. Sharing stays off until you choose a folder. What you download and share is your responsibility.

## Install

Download **VinylocitySetup.exe** from the [latest release](https://github.com/Anshuman-Singh-14/vinylocity/releases/latest). It needs Windows 11 and installs for you only, without administrator rights.

The installer isn't signed, so Windows will say it doesn't know the publisher: choose **More info**, then **Run anyway**.

## What goes online

Nothing, until you turn it on or use it:

| Feature | Sends | To |
| --- | --- | --- |
| Lyrics | Artist, title, album, length | lrclib.net |
| Album information, missing albums, new artists | Artist and album names | musicbrainz.org, coverartarchive.org, listenbrainz.org |
| Headphone corrections | The model you pick | github.com |
| Soulseek | Your searches, and the folder you share | The Soulseek network |

Your keys and passwords are encrypted by Windows and never logged. Logs stay on your PC, in `%LOCALAPPDATA%\Vinylocity\logs`.

## Run it from the code

You need Windows 11, Python 3.12 and Node 24.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python tools\get_engine.py
cd frontend; npm ci; npm run build; cd ..
.venv\Scripts\python -m vinylocity
```

`get_engine.py` downloads mpv (32 MB), which does the playing.

Tests: `.venv\Scripts\python -m pytest -p no:faulthandler`, and `npm test` in `frontend`.

Installer: install `".[exe]"` and [Inno Setup 7](https://jrsoftware.org/isinfo.php), then `.venv\Scripts\python tools\build.py --installer` makes `dist\VinylocitySetup.exe`.

## Licence

[GPL-3.0-or-later](LICENSE). Playing is done by [mpv](https://mpv.io) and [FFmpeg](https://ffmpeg.org), the glass is [Frostpane](https://github.com/Anshuman-Singh-14/frostpane) and the logs are [LogLoom](https://github.com/Anshuman-Singh-14/logloom). The installed app has the licences of everything inside it in `_internal\licences`, and `_internal\engine\SOURCE.txt` says where the engine's source code is.
