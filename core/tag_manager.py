from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from mutagen import MutagenError
from mutagen.id3 import (
    APIC,
    COMM,
    ID3,
    ID3NoHeaderError,
    TALB,
    TCOM,
    TCON,
    TDRC,
    TIT2,
    TPE1,
    TPE2,
    TPOS,
    TRCK,
    TYER,
    USLT,
)
from mutagen.mp3 import MP3
from PIL import Image, ImageOps

from core.models import TagPatch, TrackInfo

_HANGUL_RE = re.compile(r"[\uac00-\ud7a3]")
_LATIN1_HIGH_RE = re.compile(r"[\u0080-\u00ff]")


def scan_mp3_files(
    paths: Sequence[Path],
    recursive: bool = True,
) -> List[Path]:
    """Collect all valid .mp3 paths from files and directories, ignoring macOS AppleDouble files."""
    discovered: Dict[str, Path] = {}

    for raw_path in paths:
        p = Path(raw_path).expanduser().resolve()
        if not p.exists():
            continue
        if p.is_file():
            if p.suffix.lower() == ".mp3" and not p.name.startswith("._"):
                discovered[str(p)] = p
        elif p.is_dir():
            iterator = p.rglob("*") if recursive else p.glob("*")
            for child in iterator:
                if (
                    child.is_file()
                    and child.suffix.lower() == ".mp3"
                    and not child.name.startswith("._")
                ):
                    resolved = child.resolve()
                    discovered[str(resolved)] = resolved

    return sorted(discovered.values(), key=lambda item: str(item).lower())


def try_fix_korean_mojibake(text: str) -> Tuple[str, bool]:
    """
    Detect and restore CP949/EUC-KR Korean text erroneously decoded as ISO-8859-1 (Latin-1).
    Avoids false positives on Western European accented names (e.g., Beyoncé, Björk).
    """
    if not text or not _LATIN1_HIGH_RE.search(text) or _HANGUL_RE.search(text):
        return text, False

    try:
        raw_bytes = text.encode("latin-1")
    except UnicodeEncodeError:
        return text, False

    for enc in ("cp949", "euc-kr"):
        try:
            decoded = raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue

        hangul_count = len(_HANGUL_RE.findall(decoded))
        if hangul_count == 0:
            continue

        valid_chars = sum(
            1
            for ch in decoded
            if ("\uac00" <= ch <= "\ud7a3")
            or ("\u3131" <= ch <= "\u318e")
            or (32 <= ord(ch) <= 126)
        )
        if len(decoded) > 0 and (valid_chars / len(decoded)) >= 0.7:
            return decoded, True

    return text, False


def detect_korean_mojibake(text: str) -> bool:
    """Return True if the string appears to be Latin-1 garbled Korean CP949 text."""
    _, is_fixed = try_fix_korean_mojibake(text)
    return is_fixed


def _first_text(tags: ID3, frame_keys: Sequence[str]) -> str:
    for key in frame_keys:
        frames = tags.getall(key)
        if frames:
            val = getattr(frames[0], "text", None)
            if val:
                return str(val[0]).strip()
    return ""


def get_image_dimensions(raw_bytes: bytes) -> Tuple[int, int]:
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            return img.size
    except Exception:
        return (0, 0)


def prepare_album_art(
    raw_bytes: bytes,
    max_dimension: int = 1000,
    prefer_jpeg: bool = True,
) -> Tuple[bytes, str, Tuple[int, int]]:
    """
    Validate, orient, optionally downscale, and normalize an image for ID3 APIC embedding.
    Returns (encoded_bytes, mime_type, (width, height)).
    """
    with Image.open(io.BytesIO(raw_bytes)) as img:
        img = ImageOps.exif_transpose(img)
        orig_format = (img.format or "").upper()

        width, height = img.size
        if max_dimension > 0 and (width > max_dimension or height > max_dimension):
            img.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
            width, height = img.size

        has_alpha = img.mode in ("RGBA", "LA") or (
            img.mode == "P" and "transparency" in img.info
        )

        out = io.BytesIO()
        if not prefer_jpeg and (orig_format == "PNG" or has_alpha):
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA" if has_alpha else "RGB")
            img.save(out, format="PNG", optimize=True)
            return out.getvalue(), "image/png", (width, height)

        if img.mode != "RGB":
            if has_alpha:
                bg = Image.new("RGB", img.size, (255, 255, 255))
                rgba = img.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[3])
                img = bg
            else:
                img = img.convert("RGB")

        img.save(out, format="JPEG", quality=92, optimize=True)
        return out.getvalue(), "image/jpeg", (width, height)


def read_track(file_path: Path) -> TrackInfo:
    """Read audio stream properties, ID3 tags, and embedded cover art from an MP3 file."""
    path = Path(file_path).resolve()
    info = TrackInfo(file_path=path)

    try:
        info.file_size_bytes = path.stat().st_size
    except OSError as exc:
        info.read_error = str(exc)
        return info

    # 1. Read MPEG stream properties (tolerate tag-only or malformed stream headers)
    try:
        mp3 = MP3(path)
        if mp3.info is not None:
            info.duration_sec = float(getattr(mp3.info, "length", 0.0) or 0.0)
            bitrate = int(getattr(mp3.info, "bitrate", 0) or 0)
            info.bitrate_kbps = bitrate // 1000 if bitrate > 1000 else bitrate
            info.sample_rate_hz = int(getattr(mp3.info, "sample_rate", 0) or 0)
    except MutagenError:
        pass
    except Exception as exc:
        info.read_error = str(exc)

    # 2. Read ID3 frames
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        return info
    except Exception as exc:
        info.read_error = str(exc)
        return info

    info.title = _first_text(tags, ("TIT2",))
    info.artist = _first_text(tags, ("TPE1",))
    info.album = _first_text(tags, ("TALB",))
    info.album_artist = _first_text(tags, ("TPE2",))
    info.track_number = _first_text(tags, ("TRCK",))
    info.disc_number = _first_text(tags, ("TPOS",))

    raw_year = _first_text(tags, ("TDRC", "TYER"))
    if raw_year:
        year_match = re.match(r"^(\d{4})", raw_year)
        info.year = year_match.group(1) if year_match else raw_year

    info.genre = _first_text(tags, ("TCON",))
    info.composer = _first_text(tags, ("TCOM",))

    comm_frames = tags.getall("COMM")
    if comm_frames:
        # Prefer standard empty-description comment frame over iTunes internal SoundCheck frames
        chosen_comm = next(
            (
                f
                for f in comm_frames
                if not getattr(f, "desc", "").startswith("iTun")
            ),
            comm_frames[0],
        )
        if getattr(chosen_comm, "text", None):
            info.comment = str(chosen_comm.text[0]).strip()

    uslt_frames = tags.getall("USLT")
    if uslt_frames:
        info.lyrics = str(getattr(uslt_frames[0], "text", "") or "").strip()

    apic_frames = tags.getall("APIC")
    if apic_frames:
        front_cover = next(
            (f for f in apic_frames if getattr(f, "type", 0) == 3),
            apic_frames[0],
        )
        art_bytes = getattr(front_cover, "data", None)
        if art_bytes:
            info.has_album_art = True
            info.album_art_data = bytes(art_bytes)
            info.album_art_mime = str(getattr(front_cover, "mime", "image/jpeg") or "image/jpeg")
            info.album_art_size = get_image_dimensions(info.album_art_data)

    info.has_mojibake_suspect = any(
        detect_korean_mojibake(val)
        for val in (
            info.title,
            info.artist,
            info.album,
            info.album_artist,
            info.genre,
            info.composer,
            info.comment,
        )
    )
    return info


def read_tracks_batch(
    paths: Sequence[Path],
    progress_cb: Optional[Callable[[int, int, Path], None]] = None,
) -> List[TrackInfo]:
    """Read multiple MP3 files with optional progress callback."""
    results: List[TrackInfo] = []
    total = len(paths)
    for idx, p in enumerate(paths, start=1):
        if progress_cb:
            progress_cb(idx, total, p)
        results.append(read_track(p))
    return results


def _set_or_delete_text_frame(tags: ID3, frame_key: str, frame_cls, value: Optional[str]) -> None:
    if value is None:
        return
    tags.delall(frame_key)
    cleaned = value.strip()
    if cleaned:
        # encoding=1 (UTF-16 with BOM) ensures universal ID3v2.3 compatibility across Windows, macOS, and car audio
        tags.add(frame_cls(encoding=1, text=[cleaned]))


def apply_tag_patch(file_path: Path, patch: TagPatch) -> TrackInfo:
    """Apply a TagPatch to an MP3 file using universal ID3v2.3 UTF-16 encoding and return updated TrackInfo."""
    path = Path(file_path).resolve()
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()

    _set_or_delete_text_frame(tags, "TIT2", TIT2, patch.title)
    _set_or_delete_text_frame(tags, "TPE1", TPE1, patch.artist)
    _set_or_delete_text_frame(tags, "TALB", TALB, patch.album)
    _set_or_delete_text_frame(tags, "TPE2", TPE2, patch.album_artist)
    _set_or_delete_text_frame(tags, "TRCK", TRCK, patch.track_number)
    _set_or_delete_text_frame(tags, "TPOS", TPOS, patch.disc_number)
    _set_or_delete_text_frame(tags, "TCON", TCON, patch.genre)
    _set_or_delete_text_frame(tags, "TCOM", TCOM, patch.composer)

    if patch.year is not None:
        tags.delall("TDRC")
        tags.delall("TYER")
        cleaned_year = patch.year.strip()
        if cleaned_year:
            tags.add(TDRC(encoding=1, text=[cleaned_year]))
            tags.add(TYER(encoding=1, text=[cleaned_year[:4]]))

    if patch.comment is not None:
        # Preserve iTunes SoundCheck/normalization COMM frames while replacing user comment frames
        preserved = [
            f for f in tags.getall("COMM") if getattr(f, "desc", "").startswith("iTun")
        ]
        tags.delall("COMM")
        for f in preserved:
            tags.add(f)
        cleaned_comment = patch.comment.strip()
        if cleaned_comment:
            tags.add(COMM(encoding=1, lang="kor", desc="", text=[cleaned_comment]))

    if patch.lyrics is not None:
        tags.delall("USLT")
        cleaned_lyrics = patch.lyrics.strip()
        if cleaned_lyrics:
            tags.add(USLT(encoding=1, lang="kor", desc="", text=cleaned_lyrics))

    if patch.album_art_action == "clear":
        tags.delall("APIC")
    elif patch.album_art_action == "set" and patch.album_art_data:
        art_bytes, mime, _ = prepare_album_art(
            patch.album_art_data,
            prefer_jpeg=(patch.album_art_mime != "image/png"),
        )
        tags.delall("APIC")
        tags.add(
            APIC(
                encoding=1,
                mime=mime,
                type=3,  # Front Cover
                desc="Cover",
                data=art_bytes,
            )
        )

    tags.update_to_v23()
    tags.save(path, v2_version=3)
    return read_track(path)


def fix_track_mojibake(file_path: Path) -> Tuple[TrackInfo, bool]:
    """Repair garbled CP949 Korean strings across all text frames of an MP3 file."""
    track = read_track(file_path)
    changed = False

    def fix_field(val: str) -> Optional[str]:
        nonlocal changed
        fixed, ok = try_fix_korean_mojibake(val)
        if ok:
            changed = True
            return fixed
        return None

    patch = TagPatch(
        title=fix_field(track.title),
        artist=fix_field(track.artist),
        album=fix_field(track.album),
        album_artist=fix_field(track.album_artist),
        genre=fix_field(track.genre),
        composer=fix_field(track.composer),
        comment=fix_field(track.comment),
        lyrics=fix_field(track.lyrics),
    )

    if not changed:
        return track, False
    return apply_tag_patch(file_path, patch), True


def export_album_art(track: TrackInfo, output_path: Path) -> Path:
    """Save embedded album art to an image file on disk."""
    if not track.has_album_art or not track.album_art_data:
        raise ValueError("이 MP3 파일에는 저장된 앨범아트가 없습니다.")

    out = Path(output_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    ext = out.suffix.lower()

    with Image.open(io.BytesIO(track.album_art_data)) as img:
        img = ImageOps.exif_transpose(img)
        if ext == ".png":
            img.save(out, format="PNG")
        else:
            if img.mode != "RGB":
                img = img.convert("RGB")
            img.save(out, format="JPEG", quality=95)
    return out


_PLACEHOLDER_PATTERNS = {
    "track": r"(?P<track>\d{1,3})",
    "disc": r"(?P<disc>\d{1,2})",
    "year": r"(?P<year>\d{4})",
    "artist": r"(?P<artist>.+?)",
    "album": r"(?P<album>.+?)",
    "title": r"(?P<title>.+)",
}


def infer_tags_from_filename(
    file_path: Path,
    pattern: str = "auto",
    only_fill_empty: bool = True,
    existing: Optional[TrackInfo] = None,
) -> TagPatch:
    """
    Extract ID3 tags from filename (and parent directories when pattern == 'auto').
    Supported explicit tokens: {track}, {artist}, {album}, {title}, {year}, {disc}.
    """
    stem = file_path.stem.strip()
    extracted: Dict[str, str] = {}

    if pattern and pattern != "auto":
        # Convert template like "{track} - {artist} - {title}" into regex
        escaped = re.escape(pattern.strip())
        for key, regex_frag in _PLACEHOLDER_PATTERNS.items():
            token = re.escape("{" + key + "}")
            if token in escaped:
                escaped = escaped.replace(token, regex_frag, 1)
        match = re.match(f"^{escaped}$", stem)
        if match:
            extracted = {k: v.strip() for k, v in match.groupdict().items() if v and v.strip()}
    else:
        # Smart automatic inference
        # 1) "01 - Artist - Title" or "01. Artist - Title"
        m = re.match(r"^(?P<track>\d{1,3})\s*[-._]\s*(?P<artist>[^-]+?)\s+-\s+(?P<title>.+)$", stem)
        if m:
            extracted.update({k: v.strip() for k, v in m.groupdict().items()})
        else:
            # 2) "01 - Title" or "01. Title" or "01 Title"
            m2 = re.match(r"^(?P<track>\d{1,3})(?:\s*[-._]\s*|\s+)(?P<title>.+)$", stem)
            if m2:
                extracted.update({k: v.strip() for k, v in m2.groupdict().items()})
            else:
                # 3) "Artist - Title"
                m3 = re.match(r"^(?P<artist>[^-]+?)\s+-\s+(?P<title>.+)$", stem)
                if m3:
                    extracted.update({k: v.strip() for k, v in m3.groupdict().items()})
                else:
                    extracted["title"] = stem

        # Check parent directory for "[2023] AlbumName" or "Artist/AlbumName"
        parent_name = file_path.parent.name.strip()
        if parent_name and parent_name.lower() not in ("music", "mp3", "downloads", "download", "바탕 화면", "desktop"):
            ym = re.match(r"^[\[(](?P<year>\d{4})[\])]\s*(?P<album>.+)$", parent_name)
            if ym:
                extracted.setdefault("year", ym.group("year"))
                extracted.setdefault("album", ym.group("album").strip())

    def pick(field_name: str, current_val: str) -> Optional[str]:
        new_val = extracted.get(field_name, "").strip()
        if not new_val:
            return None
        if only_fill_empty and current_val.strip():
            return None
        return new_val

    cur = existing or TrackInfo(file_path=file_path)
    return TagPatch(
        title=pick("title", cur.title),
        artist=pick("artist", cur.artist),
        album=pick("album", cur.album),
        track_number=pick("track", cur.track_number),
        disc_number=pick("disc", cur.disc_number),
        year=pick("year", cur.year),
    )
