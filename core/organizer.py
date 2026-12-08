from __future__ import annotations

import json
import re
import shutil
import uuid
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from core.models import HistoryBatch, OrganizePlanItem, OrganizeRule, TrackInfo

PRESET_PATTERNS: List[Tuple[str, str]] = [
    ("앨범별 기본 정리 (추천): 앨범아티스트 / 앨범 / 트랙 - 제목", "{album_artist}/{album}/{track} - {title}"),
    ("연도 포함 앨범 정리: 앨범아티스트 / [연도] 앨범 / 트랙 - 제목", "{album_artist}/[{year}] {album}/{track} - {title}"),
    ("앨범 단독 폴더: 앨범 (앨범아티스트) / 트랙 - 제목", "{album} ({album_artist})/{track} - {title}"),
    ("장르 + 앨범별 정리: 장르 / 앨범아티스트 / 앨범 / 트랙 - 제목", "{genre}/{album_artist}/{album}/{track} - {title}"),
    ("아티스트별 단일 폴더: 아티스트 / 아티스트 - 제목", "{artist}/{artist} - {title}"),
    ("연도별 분류: 연도 / 앨범아티스트 - 앨범 / 트랙 - 제목", "{year}/{album_artist} - {album}/{track} - {title}"),
]

_FORBIDDEN_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

DEFAULT_HISTORY_PATH = Path.home() / ".mp3_organizer" / "history.json"


def sanitize_segment(text: str, fallback: str = "미분류") -> str:
    """Sanitize a single folder or filename segment for safe cross-platform (Windows/macOS/Linux) paths."""
    cleaned = _FORBIDDEN_CHARS_RE.sub("_", (text or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned)
    # Windows disallows trailing dots or spaces on directory/file names
    cleaned = cleaned.strip(" .")
    if not cleaned:
        cleaned = fallback
    if cleaned.upper() in _WINDOWS_RESERVED:
        cleaned = f"_{cleaned}"
    return cleaned


def render_relative_path(track: TrackInfo, rule: OrganizeRule) -> Path:
    """
    Render a TrackInfo into a relative destination Path using rule.pattern.
    Smartly collapses empty optional tokens (like missing {year} or {track}) so ugly brackets/dashes don't remain.
    """
    artist = track.artist.strip() or track.album_artist.strip() or rule.unknown_artist_label
    album_artist = track.effective_album_artist or rule.unknown_artist_label
    album = track.album.strip() or rule.unknown_album_label
    title = track.display_title
    genre = track.genre.strip() or rule.unknown_genre_label
    year = track.year.strip()
    track_no = track.padded_track(rule.pad_track_digits)
    disc_no = track.padded_disc()

    raw_pattern = rule.pattern.strip().replace("\\", "/")
    if raw_pattern.lower().endswith(".mp3"):
        raw_pattern = raw_pattern[:-4]

    raw_segments = [seg for seg in raw_pattern.split("/") if seg.strip()]
    if not raw_segments:
        raw_segments = ["{album_artist}", "{album}", "{track} - {title}"]

    values = {
        "artist": artist,
        "album_artist": album_artist,
        "album": album,
        "title": title,
        "genre": genre,
        "year": year,
        "track": track_no,
        "disc": disc_no,
    }

    rendered_segments: List[str] = []
    for idx, seg_tpl in enumerate(raw_segments):
        seg = seg_tpl
        # Clean up empty optional {year} wrappers like "[{year}] " or "({year}) "
        if not year:
            seg = re.sub(r"\[\{year\}\]\s*", "", seg)
            seg = re.sub(r"\(\{year\}\)\s*", "", seg)
            seg = re.sub(r"\{year\}\s*[-._]\s*", "", seg)
        # Clean up empty optional {track} prefixes like "{track} - " or "{track}. "
        if not track_no:
            seg = re.sub(r"\{track\}\s*[-._]\s*", "", seg)
            seg = re.sub(r"\{track\}\s+", "", seg)
        # Clean up empty optional {disc} prefixes like "{disc}-"
        if not disc_no:
            seg = re.sub(r"\{disc\}\s*[-._]\s*", "", seg)

        for key, val in values.items():
            seg = seg.replace("{" + key + "}", val)

        is_last = idx == len(raw_segments) - 1
        fallback = sanitize_segment(track.file_path.stem, "track") if is_last else "미분류"
        clean_seg = sanitize_segment(seg, fallback=fallback)
        rendered_segments.append(clean_seg)

    rendered_segments[-1] = f"{rendered_segments[-1]}.mp3"
    return Path(*rendered_segments)


def _unique_nonconflicting_path(candidate: Path, reserved_lower: Set[str], source_resolved: Path) -> Path:
    """Append ' (2)', ' (3)', ... until path neither collides on disk nor within the current batch."""
    parent = candidate.parent
    stem = candidate.stem
    suffix = candidate.suffix
    counter = 2
    while True:
        alt = parent / f"{stem} ({counter}){suffix}"
        alt_key = str(alt).lower()
        on_disk_conflict = alt.exists() and alt.resolve() != source_resolved
        if alt_key not in reserved_lower and not on_disk_conflict:
            return alt
        counter += 1


def build_organize_plan(
    tracks: Sequence[TrackInfo],
    rule: OrganizeRule,
) -> List[OrganizePlanItem]:
    """
    Generate a complete Dry-Run file movement/copy plan without modifying disk.
    Detects both on-disk collisions and intra-batch filename collisions.
    """
    base_dir = Path(rule.base_output_dir).expanduser().resolve()
    plan: List[OrganizePlanItem] = []
    reserved_lower: Set[str] = set()

    for track in tracks:
        src = track.file_path.resolve()
        rel = render_relative_path(track, rule)
        dst = (base_dir / rel).resolve()

        if src == dst:
            reserved_lower.add(str(dst).lower())
            plan.append(
                OrganizePlanItem(
                    source_path=src,
                    target_path=dst,
                    status="same_path",
                    enabled=False,
                    track_title=track.display_title,
                    artist_label=track.display_artist,
                    album_label=track.display_album,
                    note="이미 목표 경로에 위치함",
                    cover_bytes=track.album_art_data if track.has_album_art else None,
                )
            )
            continue

        dst_key = str(dst).lower()
        has_collision = (dst_key in reserved_lower) or (dst.exists() and dst.resolve() != src)

        if not has_collision:
            reserved_lower.add(dst_key)
            plan.append(
                OrganizePlanItem(
                    source_path=src,
                    target_path=dst,
                    status="ready",
                    enabled=True,
                    track_title=track.display_title,
                    artist_label=track.display_artist,
                    album_label=track.display_album,
                    note="정상 정리 예정",
                    cover_bytes=track.album_art_data if track.has_album_art else None,
                )
            )
        elif rule.conflict_policy == "rename":
            renamed_dst = _unique_nonconflicting_path(dst, reserved_lower, src)
            reserved_lower.add(str(renamed_dst).lower())
            plan.append(
                OrganizePlanItem(
                    source_path=src,
                    target_path=renamed_dst,
                    status="conflict_renamed",
                    enabled=True,
                    track_title=track.display_title,
                    artist_label=track.display_artist,
                    album_label=track.display_album,
                    note=f"중복 파일명 자동 번호 부여 ({renamed_dst.name})",
                    cover_bytes=track.album_art_data if track.has_album_art else None,
                )
            )
        elif rule.conflict_policy == "skip":
            plan.append(
                OrganizePlanItem(
                    source_path=src,
                    target_path=dst,
                    status="conflict_skip",
                    enabled=False,
                    track_title=track.display_title,
                    artist_label=track.display_artist,
                    album_label=track.display_album,
                    note="동일 파일 존재 - 건너뜀",
                    cover_bytes=track.album_art_data if track.has_album_art else None,
                )
            )
        else:  # overwrite
            reserved_lower.add(dst_key)
            plan.append(
                OrganizePlanItem(
                    source_path=src,
                    target_path=dst,
                    status="overwrite",
                    enabled=True,
                    track_title=track.display_title,
                    artist_label=track.display_artist,
                    album_label=track.display_album,
                    note="기존 파일 덮어쓰기",
                    cover_bytes=track.album_art_data if track.has_album_art else None,
                )
            )

    return plan


def load_history(history_file: Path = DEFAULT_HISTORY_PATH) -> List[HistoryBatch]:
    """Load saved folder organization batches from disk."""
    if not history_file.exists():
        return []
    try:
        raw = json.loads(history_file.read_text(encoding="utf-8"))
        batches: List[HistoryBatch] = []
        for entry in raw:
            batches.append(HistoryBatch(**entry))
        return batches
    except Exception:
        return []


def save_history(batches: Sequence[HistoryBatch], history_file: Path = DEFAULT_HISTORY_PATH) -> None:
    """Persist folder organization history batches to JSON."""
    history_file.parent.mkdir(parents=True, exist_ok=True)
    serialized = [asdict(b) for b in batches[-50:]]  # Keep latest 50 batches
    history_file.write_text(
        json.dumps(serialized, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _cleanup_empty_dirs(directories: Sequence[Path], stop_roots: Set[Path]) -> None:
    """Remove empty directories bottom-up without deleting stop_roots or system folders."""
    sorted_dirs = sorted(
        {d.resolve() for d in directories},
        key=lambda p: len(p.parts),
        reverse=True,
    )
    for d in sorted_dirs:
        cur = d
        while cur not in stop_roots and cur.parent != cur:
            if not cur.exists() or not cur.is_dir():
                cur = cur.parent
                continue
            # Check if directory only has .DS_Store or is genuinely empty
            entries = list(cur.iterdir())
            if not entries:
                try:
                    cur.rmdir()
                except OSError:
                    break
                cur = cur.parent
            elif len(entries) == 1 and entries[0].name == ".DS_Store":
                try:
                    entries[0].unlink()
                    cur.rmdir()
                except OSError:
                    break
                cur = cur.parent
            else:
                break


def execute_organize_plan(
    plan: Sequence[OrganizePlanItem],
    rule: OrganizeRule,
    source_roots: Sequence[Path] = (),
    history_file: Path = DEFAULT_HISTORY_PATH,
    progress_cb: Optional[Callable[[int, int, Path], None]] = None,
) -> Tuple[HistoryBatch, Dict[Path, Path], List[str]]:
    """
    Execute enabled items in an OrganizePlanItem list, record undo history, and return:
    (history_batch, old_to_new_path_map, errors).
    """
    active_items = [item for item in plan if item.enabled and item.source_path != item.target_path]
    total = len(active_items)

    executed_records: List[Dict[str, str]] = []
    created_covers: List[str] = []
    touched_source_dirs: List[Path] = []
    path_map: Dict[Path, Path] = {}
    errors: List[str] = []

    for idx, item in enumerate(active_items, start=1):
        if progress_cb:
            progress_cb(idx, total, item.source_path)

        src = item.source_path
        dst = item.target_path
        if not src.exists():
            errors.append(f"원본 파일을 찾을 수 없음: {src}")
            continue

        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if rule.mode == "copy":
                shutil.copy2(src, dst)
            else:
                touched_source_dirs.append(src.parent)
                shutil.move(str(src), str(dst))
                path_map[src] = dst

            executed_records.append({"src": str(src), "dst": str(dst)})

            if rule.save_folder_cover and item.cover_bytes:
                cover_path = dst.parent / "cover.jpg"
                if not cover_path.exists():
                    try:
                        from core.tag_manager import prepare_album_art

                        jpg_bytes, _, _ = prepare_album_art(item.cover_bytes, prefer_jpeg=True)
                        cover_path.write_bytes(jpg_bytes)
                        created_covers.append(str(cover_path))
                    except Exception:
                        pass
        except Exception as exc:
            errors.append(f"{src.name} 처리 실패: {exc}")

    if rule.mode == "move" and rule.remove_empty_source_dirs and touched_source_dirs:
        stop_set = {Path(rule.base_output_dir).resolve(), Path.home().resolve()}
        stop_set.update(Path(r).resolve() for r in source_roots)
        _cleanup_empty_dirs(touched_source_dirs, stop_set)

    batch = HistoryBatch(
        batch_id=uuid.uuid4().hex[:10],
        timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        mode=rule.mode,
        base_output_dir=str(Path(rule.base_output_dir).resolve()),
        pattern=rule.pattern,
        items=executed_records,
        created_covers=created_covers,
        undone=False,
    )

    if executed_records:
        batches = load_history(history_file)
        batches.append(batch)
        save_history(batches, history_file)

    return batch, path_map, errors


def undo_history_batch(
    batch_id: str,
    history_file: Path = DEFAULT_HISTORY_PATH,
) -> Tuple[int, List[str], Dict[Path, Path]]:
    """
    Revert a previously executed move or copy batch safely.
    Returns (restored_file_count, errors, dst_to_original_src_map).
    """
    batches = load_history(history_file)
    target_batch = next((b for b in batches if b.batch_id == batch_id), None)
    if target_batch is None:
        raise ValueError(f"작업 기록({batch_id})을 찾을 수 없습니다.")
    if target_batch.undone:
        raise ValueError("이미 실행 취소(원상복구)된 작업입니다.")

    restored = 0
    errors: List[str] = []
    restored_map: Dict[Path, Path] = {}
    created_target_dirs: List[Path] = []

    # Remove auto-generated cover.jpg files first
    for cover_str in target_batch.created_covers:
        cp = Path(cover_str)
        if cp.exists():
            try:
                cp.unlink()
            except OSError:
                pass

    # Process in reverse order
    for rec in reversed(target_batch.items):
        orig_src = Path(rec["src"])
        curr_dst = Path(rec["dst"])
        created_target_dirs.append(curr_dst.parent)

        if target_batch.mode == "move":
            if not curr_dst.exists():
                errors.append(f"복구할 파일이 현재 위치에 없습니다: {curr_dst}")
                continue
            if orig_src.exists():
                errors.append(f"원래 위치에 이미 다른 파일이 존재하여 건너뜁니다: {orig_src}")
                continue
            try:
                orig_src.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(curr_dst), str(orig_src))
                restored_map[curr_dst] = orig_src
                restored += 1
            except Exception as exc:
                errors.append(f"{curr_dst.name} 복구 실패: {exc}")
        else:  # copy mode undo: only delete copied file if original still exists!
            if not curr_dst.exists():
                continue
            if not orig_src.exists():
                errors.append(f"원본 파일({orig_src})이 없어 안전을 위해 복사본({curr_dst})을 유지합니다.")
                continue
            try:
                curr_dst.unlink()
                restored += 1
            except Exception as exc:
                errors.append(f"{curr_dst.name} 복사본 제거 실패: {exc}")

    stop_roots = {Path(target_batch.base_output_dir).resolve(), Path.home().resolve()}
    _cleanup_empty_dirs(created_target_dirs, stop_roots)

    target_batch.undone = True
    target_batch.undone_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_history(batches, history_file)

    return restored, errors, restored_map
