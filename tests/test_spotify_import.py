"""Spotify → YouTube: search Spotify, see and change the YouTube match of each song, cut playlists."""
import pytest
from helpers import FakeDownloader, add_song, wait

from swimtunes import accounts, spotify
from swimtunes.web import create_app


class NoLookup:
    """Genre lookup that answers at once without the network."""
    def lookup(self, artist, title, hints=None):
        return {"genre": "Pop", "tags": []}

    def save(self):
        pass


class MatchDownloader(FakeDownloader):
    """YouTube search results like the real ones: a studio upload, a live one, a long music video."""
    def search(self, query, n=6):
        if "Nowhere" in query:
            return []
        artist, title = query.split(" - ", 1)
        return [
            {"id": "live01abcde", "title": f"{artist} - {title} (Live at Wembley)", "channel": artist, "duration": 260},
            {"id": "topic1abcde", "title": title, "channel": f"{artist} - Topic", "duration": 201},
            {"id": "mv0001abcde", "title": f"{artist} - {title} (Official Video)", "channel": artist, "duration": 245},
        ]

    def video_info(self, vid):
        return {"id": vid, "title": "Pasted video", "channel": "Someone", "duration": 199}


def spotify_playlist(monkeypatch, n=3, truncated=False):
    tracks = [{"title": "Levitating", "artist": "Dua Lipa", "duration": 203},
              {"title": "Song From Nowhere", "artist": "Nobody", "duration": 180},
              {"title": "Blinding Lights", "artist": "The Weeknd", "duration": 200}][:n]
    monkeypatch.setattr(spotify, "fetch", lambda url: {"name": "Top Hits", "tracks": tracks, "truncated": truncated})


def test_find_matches_best_first(lib):
    d = MatchDownloader(lib, log=lambda _: None)
    found = d.find_matches("Dua Lipa", "Levitating", 203)
    assert [m["id"] for m in found] == ["topic1abcde", "mv0001abcde", "live01abcde"]
    assert found[0]["good"] and not found[-1]["good"]          # a live version is never a good match
    assert found[0]["channel"] == "Dua Lipa - Topic" and found[0]["duration"] == 201


@pytest.mark.parametrize("link", ["https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3", "https://youtu.be/dQw4w9WgXcQ",
                                  "https://music.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"])
def test_match_from_pasted_link(lib, link):
    m = MatchDownloader(lib, log=lambda _: None).match_from_link(link)
    assert m["id"] == "dQw4w9WgXcQ" and m["manual"] and m["title"] == "Pasted video"


def test_match_from_link_refuses_other_text(lib):
    with pytest.raises(ValueError):
        MatchDownloader(lib, log=lambda _: None).match_from_link("https://open.spotify.com/track/x")


def test_preview_shows_the_youtube_match_of_spotify_songs(lib, monkeypatch):
    spotify_playlist(monkeypatch)
    add_song(lib, "Old", "The Weeknd", "Blinding Lights")
    c = create_app(lib, downloader_cls=MatchDownloader, meta_lookup=NoLookup()).test_client()
    j = wait(c, c.post("/api/preview", json={"urls": "https://open.spotify.com/playlist/abc"}).get_json()["id"])
    assert j["status"] == "done", j["log"]
    lev, nowhere, have = j["result"]["items"]
    assert lev["video_id"] == "topic1abcde" and lev["yt_state"] == "good"
    assert [a["id"] for a in lev["alts"]] == ["mv0001abcde", "live01abcde"]
    assert nowhere["yt_state"] == "none" and not nowhere.get("video_id")   # searched again when downloading
    assert have["existing"] and "match" not in have                        # songs we have aren't searched
    assert j["result"]["truncated"] == []
    assert {"log.pv_matching", "log.pv_matched"} <= {line["k"] for line in j["log"]}


def test_download_uses_the_chosen_video(lib, monkeypatch):
    c = create_app(lib, downloader_cls=MatchDownloader, meta_lookup=NoLookup()).test_client()
    item = {"id": 0, "kind": "spotify", "video_id": "mv0001abcde", "artist": "Dua Lipa", "title": "Levitating",
            "duration": 203, "meta": {"genre": "Pop"}, "folder": "Swim"}
    j = wait(c, c.post("/api/download", json={"items": [item]}).get_json()["id"])
    assert j["status"] == "done", j["log"]
    assert lib.tracks("Swim")[0].source == "youtube:mv0001abcde"   # not the search's first choice


def test_match_endpoint(lib):
    c = create_app(lib, downloader_cls=MatchDownloader, meta_lookup=NoLookup()).test_client()
    r = c.post("/api/match", json={"artist": "Dua Lipa", "title": "Levitating", "duration": 203}).get_json()
    assert r["matches"][0]["id"] == "topic1abcde"
    r = c.post("/api/match", json={"url": "https://youtu.be/dQw4w9WgXcQ"}).get_json()
    assert r["matches"][0]["id"] == "dQw4w9WgXcQ"
    assert c.post("/api/match", json={"url": "not a link"}).status_code == 400
    assert c.post("/api/match", json={"title": ""}).status_code == 400


def test_cut_playlist_is_flagged(lib, monkeypatch):
    spotify_playlist(monkeypatch, n=1, truncated=True)
    c = create_app(lib, downloader_cls=MatchDownloader, meta_lookup=NoLookup()).test_client()
    j = wait(c, c.post("/api/preview", json={"urls": "https://open.spotify.com/playlist/abc"}).get_json()["id"])
    assert j["result"]["truncated"] == ["Top Hits"]
    assert "log.pv_truncated" in {line["k"] for line in j["log"]}


def test_public_page_with_100_songs_counts_as_cut(monkeypatch):
    import json
    tracks = [{"title": f"Song {i}", "subtitle": "X", "duration": 1000} for i in range(100)]
    data = {"props": {"pageProps": {"state": {"data": {"entity": {"type": "playlist", "name": "Big", "trackList": tracks}}}}}}
    html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'

    class Page:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self):
            return html.encode()

    monkeypatch.setattr(accounts, "spotify_token", lambda: None)
    monkeypatch.setattr(spotify.urllib.request, "urlopen", lambda req, timeout=0: Page())
    assert spotify.fetch("https://open.spotify.com/playlist/big")["truncated"] is True
    assert spotify.fetch("https://open.spotify.com/album/big")["truncated"] is False   # albums aren't cut


def test_spotify_search(lib, monkeypatch):
    c = create_app(lib, downloader_cls=MatchDownloader, meta_lookup=NoLookup()).test_client()
    monkeypatch.setattr(accounts, "spotify_token", lambda: None)
    assert c.get("/api/spotify/search?q=top").status_code == 400          # not connected
    assert c.get("/api/spotify/search?q=").get_json() == {"results": []}

    asked = []
    def get(path):
        asked.append(path)
        return {"playlists": {"items": [None, {"id": "P1", "name": "Top 50", "owner": {"display_name": "Spotify"},
                                               "items": {"total": 50}, "images": [{"url": "https://i.scdn.co/a", "width": 300}]}]},
                "albums": {"items": [{"id": "A1", "name": "Discovery", "artists": [{"name": "Daft Punk"}], "total_tracks": 14,
                                      "release_date": "2001-03-12", "images": [],
                                      "external_urls": {"spotify": "https://open.spotify.com/album/A1"}}]}}
    monkeypatch.setattr(accounts, "spotify_token", lambda: "tok")
    monkeypatch.setattr(accounts, "spotify_get", get)
    res = c.get("/api/spotify/search", query_string={"q": "daft punk & co"}).get_json()["results"]
    assert "q=daft%20punk%20%26%20co" in asked[0] and "type=playlist,album" in asked[0]
    assert res[0] == {"kind": "playlist", "name": "Top 50", "by": "Spotify", "count": 50, "image": "https://i.scdn.co/a",
                      "url": "https://open.spotify.com/playlist/P1"}
    assert res[1]["kind"] == "album" and res[1]["by"] == "Daft Punk" and res[1]["year"] == "2001"
