from __future__ import annotations

import difflib
import re
from typing import List, Optional, Tuple

import requests

from core.models import OnlineMatch, TrackInfo

USER_AGENT = "SmartMP3Organizer/1.0 (Desktop Music Tag & Cover Organizer)"
_NOISE_RE = re.compile(
    r"(\[(?:official|mv|m/v|audio|lyrics?|hd|hq|320\s*kbps|mp3).*?\]"
    r"|\((?:official|mv|m/v|audio|lyrics?|hd|hq|320\s*kbps|mp3).*?\))",
    re.IGNORECASE,
)
_LEADING_TRACK_RE = re.compile(r"^\d{1,3}\s*[-._]\s*")


def clean_search_term(text: str) -> str:
    """Remove common filename noise like [Official Audio], 320kbps, or leading track numbers."""
    cleaned = _NOISE_RE.sub(" ", text or "")
    cleaned = cleaned.replace("_", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def build_track_query(track: TrackInfo) -> str:
    """Construct an effective search query from TrackInfo tags or filename."""
    title = clean_search_term(track.title) or clean_search_term(
        _LEADING_TRACK_RE.sub("", track.file_path.stem)
    )
    artist = clean_search_term(track.artist or track.album_artist)
    if artist and artist not in ("미분류 아티스트", "Unknown Artist"):
        if artist.lower() not in title.lower():
            return f"{artist} {title}".strip()
    return title.strip()


def _upgrade_itunes_artwork(url100: str, size: int = 1000) -> str:
    if not url100:
        return ""
    return re.sub(r"\d+x\d+bb", f"{size}x{size}bb", url100)


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", (s or "").lower())


def compute_similarity_score(track: TrackInfo, match: OnlineMatch) -> float:
    """Compute similarity score [0.0 .. 1.0] between a local track and an online candidate."""
    cleaned_display = clean_search_term(_LEADING_TRACK_RE.sub("", track.display_title))
    local_title = _norm(cleaned_display)
    cand_title = _norm(match.title)
    title_sim = (
        difflib.SequenceMatcher(None, local_title, cand_title).ratio()
        if local_title and cand_title
        else 0.0
    )

    local_artist = _norm(track.artist or track.album_artist)
    cand_artist = _norm(match.artist)
    if local_artist and cand_artist:
        artist_sim = difflib.SequenceMatcher(None, local_artist, cand_artist).ratio()
    else:
        artist_sim = 0.5

    local_album = _norm(track.album)
    cand_album = _norm(match.album)
    if local_album and cand_album:
        album_sim = difflib.SequenceMatcher(None, local_album, cand_album).ratio()
        score = title_sim * 0.55 + artist_sim * 0.30 + album_sim * 0.15
    else:
        score = title_sim * 0.65 + artist_sim * 0.35

    # When ID3 tags are missing, filenames often contain "Artist - Title" or "Title - Artist"
    if not track.title.strip() and cand_title and cand_artist:
        combined_at = _norm(f"{match.artist} {match.title}")
        combined_ta = _norm(f"{match.title} {match.artist}")
        stem_sim = max(
            difflib.SequenceMatcher(None, local_title, combined_at).ratio(),
            difflib.SequenceMatcher(None, local_title, combined_ta).ratio(),
        )
        score = max(score, stem_sim)

    return round(score, 4)


def search_itunes(
    query: str,
    country: str = "KR",
    limit: int = 15,
    timeout: float = 8.0,
) -> List[OnlineMatch]:
    """
    Query Apple iTunes Search API (no API key required).
    Automatically supplements KR search with US catalog when results are sparse.
    """
    cleaned_q = query.strip()
    if not cleaned_q:
        return []

    countries = [country.upper()]
    if country.upper() != "US":
        countries.append("US")

    seen = set()
    matches: List[OnlineMatch] = []

    with requests.Session() as session:
        session.headers.update({"User-Agent": USER_AGENT})
        for idx, store in enumerate(countries):
            if idx > 0 and len(matches) >= 5:
                break
            resp = session.get(
                "https://itunes.apple.com/search",
                params={
                    "term": cleaned_q,
                    "country": store,
                    "media": "music",
                    "entity": "song",
                    "limit": limit,
                    "lang": "ko_kr" if store == "KR" else "en_us",
                },
                timeout=timeout,
            )
            resp.raise_for_status()
            payload = resp.json()

            for item in payload.get("results", []):
                title = str(item.get("trackName") or "").strip()
                artist = str(item.get("artistName") or "").strip()
                album = str(item.get("collectionName") or "").strip()
                dedup_key = (title.lower(), artist.lower(), album.lower())
                if not title or dedup_key in seen:
                    continue
                seen.add(dedup_key)

                art100 = str(item.get("artworkUrl100") or "")
                rel_date = str(item.get("releaseDate") or "")
                year = rel_date[:4] if len(rel_date) >= 4 else ""
                track_no = str(item.get("trackNumber") or "")
                track_cnt = str(item.get("trackCount") or "")
                disc_no = str(item.get("discNumber") or "")

                matches.append(
                    OnlineMatch(
                        source=f"iTunes ({store})",
                        title=title,
                        artist=artist,
                        album=album,
                        album_artist=str(item.get("collectionArtistName") or artist).strip(),
                        track_number=track_no,
                        total_tracks=track_cnt,
                        disc_number=disc_no,
                        year=year,
                        genre=str(item.get("primaryGenreName") or "").strip(),
                        artwork_thumb_url=_upgrade_itunes_artwork(art100, 300),
                        artwork_highres_url=_upgrade_itunes_artwork(art100, 1000),
                        release_id=str(item.get("collectionId") or ""),
                    )
                )

    return matches[:limit]


def search_musicbrainz(
    query: str,
    limit: int = 10,
    timeout: float = 10.0,
) -> List[OnlineMatch]:
    """Query MusicBrainz Recording API + Cover Art Archive URLs (no API key required)."""
    cleaned_q = query.strip()
    if not cleaned_q:
        return []

    matches: List[OnlineMatch] = []
    with requests.Session() as session:
        session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        resp = session.get(
            "https://musicbrainz.org/ws/2/recording/",
            params={"query": cleaned_q, "limit": limit, "fmt": "json"},
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()

        for rec in data.get("recordings", []):
            title = str(rec.get("title") or "").strip()
            credits = rec.get("artist-credit") or []
            artist_parts = []
            for c in credits:
                if isinstance(c, dict):
                    artist_parts.append(str(c.get("name") or ""))
                    artist_parts.append(str(c.get("joinphrase") or ""))
                elif isinstance(c, str):
                    artist_parts.append(c)
            artist = "".join(artist_parts).strip()

            releases = rec.get("releases") or []
            album = ""
            year = ""
            track_no = ""
            total_tracks = ""
            release_id = ""
            if releases:
                rel = releases[0]
                release_id = str(rel.get("id") or "")
                album = str(rel.get("title") or "").strip()
                date_str = str(rel.get("date") or "")
                year = date_str[:4] if len(date_str) >= 4 else ""
                media_list = rel.get("media") or []
                if media_list:
                    m0 = media_list[0]
                    total_tracks = str(m0.get("track-count") or "")
                    tr_list = m0.get("tracks") or []
                    if tr_list:
                        track_no = str(tr_list[0].get("number") or "")

            tags = rec.get("tags") or []
            genre = str(tags[0].get("name") or "").title() if tags else ""

            thumb_url = (
                f"https://coverartarchive.org/release/{release_id}/front-250"
                if release_id
                else ""
            )
            highres_url = (
                f"https://coverartarchive.org/release/{release_id}/front-1200"
                if release_id
                else ""
            )

            matches.append(
                OnlineMatch(
                    source="MusicBrainz",
                    title=title,
                    artist=artist,
                    album=album,
                    album_artist=artist,
                    track_number=track_no,
                    total_tracks=total_tracks,
                    year=year,
                    genre=genre,
                    artwork_thumb_url=thumb_url,
                    artwork_highres_url=highres_url,
                    release_id=release_id,
                )
            )

    return matches


def search_online_metadata(
    query: str,
    provider: str = "itunes",
    reference_track: Optional[TrackInfo] = None,
    limit: int = 15,
) -> List[OnlineMatch]:
    """Search online catalog and optionally rank results against a local TrackInfo."""
    if provider == "musicbrainz":
        results = search_musicbrainz(query, limit=limit)
    elif provider == "all":
        results = search_itunes(query, limit=limit)
        try:
            results.extend(search_musicbrainz(query, limit=max(5, limit // 2)))
        except Exception:
            pass
    else:
        results = search_itunes(query, limit=limit)

    if reference_track is not None:
        for item in results:
            item.score = compute_similarity_score(reference_track, item)
        results.sort(key=lambda m: m.score, reverse=True)

    return results


def download_image_bytes(
    primary_url: str,
    fallback_url: str = "",
    timeout: float = 10.0,
) -> Optional[bytes]:
    """Download album cover image bytes with automatic fallback to lower resolution URL."""
    urls = [u for u in (primary_url, fallback_url) if u]
    if primary_url and "1000x1000bb" in primary_url:
        urls.insert(1, primary_url.replace("1000x1000bb", "600x600bb"))

    with requests.Session() as session:
        session.headers.update({"User-Agent": USER_AGENT})
        for url in urls:
            try:
                resp = session.get(url, timeout=timeout)
                if resp.status_code == 200 and resp.content:
                    ctype = resp.headers.get("Content-Type", "")
                    if "image" in ctype or resp.content[:4] in (
                        b"\xff\xd8\xff\xe0",
                        b"\xff\xd8\xff\xe1",
                        b"\x89PNG",
                    ):
                        return resp.content
                    if len(resp.content) > 512:
                        return resp.content
            except requests.RequestException:
                continue
    return None


def find_best_online_match(
    track: TrackInfo,
    min_score: float = 0.45,
    fetch_cover: bool = True,
) -> Tuple[Optional[OnlineMatch], Optional[bytes]]:
    """Automatically search and select the highest-scoring online match and high-res cover art."""
    query = build_track_query(track)
    if not query:
        return None, None

    candidates = search_online_metadata(query, provider="itunes", reference_track=track, limit=10)
    if not candidates:
        return None, None

    best = candidates[0]
    if best.score < min_score:
        return None, None

    cover_bytes: Optional[bytes] = None
    if fetch_cover and (best.artwork_highres_url or best.artwork_thumb_url):
        cover_bytes = download_image_bytes(best.artwork_highres_url, best.artwork_thumb_url)

    return best, cover_bytes
