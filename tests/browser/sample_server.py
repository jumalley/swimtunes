"""A SwimTunes dashboard with a few sample songs, for the browser smoke test.

    python tests/browser/sample_server.py 8799
Offline: no update checks, no network lookups.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["SWIMTUNES_OFFLINE"] = "1"
os.environ.setdefault("SWIMTUNES_HOME", tempfile.mkdtemp(prefix="swimtunes-home-"))
sys.path.insert(0, str(Path(__file__).parents[1]))        # tests/ (helpers)
sys.path.insert(0, str(Path(__file__).parents[2]))        # the project

from helpers import FakeDownloader, add_song  # noqa: E402

from swimtunes import spotify  # noqa: E402
from swimtunes.library import Library  # noqa: E402
from swimtunes.web import create_app  # noqa: E402


class SampleDownloader(FakeDownloader):
    """YouTube search results for the Spotify sample below (no network)."""
    def search(self, query, n=6):
        artist, _, title = query.partition(" - ")
        return [{"id": "topic1abcde", "title": title, "channel": f"{artist} - Topic", "duration": 201},
                {"id": "live01abcde", "title": f"{query} (Live)", "channel": artist, "duration": 290},
                {"id": "mv0001abcde", "title": f"{query} (Official Video)", "channel": artist, "duration": 230}]


class SampleLookup:
    def lookup(self, artist, title, hints=None):
        return {"genre": "Pop", "tags": ["dance-pop"], "bpm": 120}

    def save(self):
        pass


# any Spotify link gives this playlist, cut at 100 songs like Spotify's public page does
spotify.fetch = lambda url, timeout=20: {"name": "Top Hits", "truncated": True, "tracks": [
    {"title": "Levitating", "artist": "Dua Lipa", "duration": 203},
    {"title": "Blinding Lights", "artist": "The Weeknd", "duration": 200}]}

lib = Library(Path(tempfile.mkdtemp(prefix="swimtunes-lib-")))
for folder, songs in {"doomer": [("Molchat Doma", "Sudno"), ("Kino", "Gruppa krovi")],
                      "mood": [("Lana Del Rey", "Video Games"), ("TK", "Unravel")],    # Unravel twice on purpose
                      "anime songs": [("TK", "Unravel")]}.items():
    for artist, title in songs:
        add_song(lib, folder, artist, title, seconds=1)
create_app(lib, downloader_cls=SampleDownloader, meta_lookup=SampleLookup()).run(port=int(sys.argv[1]) if len(sys.argv) > 1 else 8799)
