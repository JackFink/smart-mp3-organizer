from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Literal, Optional, Tuple


@dataclass
class TrackInfo:
    """Represents an MP3 file's audio metadata, ID3 tags, and embedded album art."""

    file_path: Path
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    track_number: str = ""
    disc_number: str = ""
    year: str = ""
    genre: str = ""
    composer: str = ""
    comment: str = ""
    lyrics: str = ""

    duration_sec: float = 0.0
    bitrate_kbps: int = 0
    sample_rate_hz: int = 0
    file_size_bytes: int = 0

    has_album_art: bool = False
    album_art_data: Optional[bytes] = field(default=None, repr=False)
    album_art_mime: str = ""
    album_art_size: Tuple[int, int] = (0, 0)

    has_mojibake_suspect: bool = False
    read_error: str = ""

    @property
    def display_title(self) -> str:
        return self.title.strip() or self.file_path.stem

    @property
    def display_artist(self) -> str:
        return self.artist.strip() or self.album_artist.strip() or "미분류 아티스트"

    @property
    def display_album(self) -> str:
        return self.album.strip() or "미분류 앨범"

    @property
    def effective_album_artist(self) -> str:
        return self.album_artist.strip() or self.artist.strip()

    @property
    def formatted_duration(self) -> str:
        if self.duration_sec <= 0:
            return "00:00"
        total_sec = int(round(self.duration_sec))
        minutes, seconds = divmod(total_sec, 60)
        hours, minutes = divmod(minutes, 60)
        if hours > 0:
            return f"{hours:d}:{minutes:02d}:{seconds:02d}"
        return f"{minutes:02d}:{seconds:02d}"

    @property
    def formatted_size(self) -> str:
        if self.file_size_bytes <= 0:
            return "0 MB"
        mb = self.file_size_bytes / (1024 * 1024)
        return f"{mb:.1f} MB"

    def padded_track(self, digits: int = 2) -> str:
        raw = self.track_number.strip()
        if not raw:
            return ""
        part = raw.split("/")[0].strip()
        match = re.match(r"^(\d+)", part)
        if not match:
            return part
        num = int(match.group(1))
        if digits > 0:
            return f"{num:0{digits}d}"
        return str(num)

    def padded_disc(self) -> str:
        raw = self.disc_number.strip()
        if not raw:
            return ""
        part = raw.split("/")[0].strip()
        match = re.match(r"^(\d+)", part)
        if not match:
            return part
        return str(int(match.group(1)))

    @property
    def is_missing_core_tags(self) -> bool:
        return not (self.title.strip() and self.artist.strip() and self.album.strip())


@dataclass
class TagPatch:
    """
    Represents a partial or full update to one or multiple MP3 files.
    Fields set to None remain unchanged (useful for multi-track batch editing).
    """

    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    album_artist: Optional[str] = None
    track_number: Optional[str] = None
    disc_number: Optional[str] = None
    year: Optional[str] = None
    genre: Optional[str] = None
    composer: Optional[str] = None
    comment: Optional[str] = None
    lyrics: Optional[str] = None

    album_art_action: Literal["keep", "set", "clear"] = "keep"
    album_art_data: Optional[bytes] = field(default=None, repr=False)
    album_art_mime: str = "image/jpeg"


@dataclass
class OnlineMatch:
    """Metadata and album art search result from online music catalogs."""

    source: str
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    track_number: str = ""
    total_tracks: str = ""
    disc_number: str = ""
    year: str = ""
    genre: str = ""
    artwork_thumb_url: str = ""
    artwork_highres_url: str = ""
    release_id: str = ""
    score: float = 0.0

    @property
    def formatted_track(self) -> str:
        if self.track_number and self.total_tracks:
            return f"{self.track_number}/{self.total_tracks}"
        return self.track_number


@dataclass
class OrganizeRule:
    """Configuration for automatic folder classification and filename formatting."""

    base_output_dir: Path
    pattern: str = "{album_artist}/{album}/{track} - {title}"
    mode: Literal["move", "copy"] = "move"
    conflict_policy: Literal["rename", "skip", "overwrite"] = "rename"
    pad_track_digits: int = 2
    save_folder_cover: bool = True
    remove_empty_source_dirs: bool = True
    unknown_artist_label: str = "미분류 아티스트"
    unknown_album_label: str = "미분류 앨범"
    unknown_genre_label: str = "기타 장르"


@dataclass
class OrganizePlanItem:
    """Single file preview entry generated during dry-run planning."""

    source_path: Path
    target_path: Path
    status: Literal["ready", "same_path", "conflict_renamed", "conflict_skip", "overwrite"]
    enabled: bool = True
    track_title: str = ""
    artist_label: str = ""
    album_label: str = ""
    note: str = ""
    cover_bytes: Optional[bytes] = field(default=None, repr=False)


@dataclass
class HistoryBatch:
    """Persistent operation record allowing safe 1-click Undo / Rollback."""

    batch_id: str
    timestamp: str
    mode: Literal["move", "copy"]
    base_output_dir: str
    pattern: str
    items: List[Dict[str, str]] = field(default_factory=list)
    created_covers: List[str] = field(default_factory=list)
    undone: bool = False
    undone_at: str = ""
