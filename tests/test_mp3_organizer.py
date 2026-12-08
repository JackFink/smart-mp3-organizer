from __future__ import annotations

import io
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from mutagen.id3 import ID3, TALB, TIT2, TPE1
from PIL import Image

# Ensure headless Qt rendering works in CI / remote Linux VM
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from core.models import OnlineMatch, OrganizeRule, TagPatch
from core.online_search import (
    build_track_query,
    compute_similarity_score,
    find_best_online_match,
)
from core.organizer import (
    build_organize_plan,
    execute_organize_plan,
    load_history,
    render_relative_path,
    sanitize_segment,
    undo_history_batch,
)
from core.tag_manager import (
    apply_tag_patch,
    detect_korean_mojibake,
    export_album_art,
    fix_track_mojibake,
    infer_tags_from_filename,
    prepare_album_art,
    read_track,
    scan_mp3_files,
    try_fix_korean_mojibake,
)
from ui.dialogs import FilenameToTagDialog, OrganizePreviewDialog, UndoHistoryDialog
from ui.main_window import MainWindow


def _create_dummy_mp3(path: Path) -> Path:
    """Create a valid minimal MPEG1 Layer3 silent MP3 file (~10 frames)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Valid MPEG1 Layer3 128kbps 44100Hz stereo frame (417 bytes per frame)
    mpeg_frame = b"\xff\xfb\x90\x00" + (b"\x00" * 413)
    path.write_bytes(mpeg_frame * 12)
    return path


def _create_test_image_bytes(
    width: int = 800,
    height: int = 800,
    color: tuple = (79, 70, 229),
    fmt: str = "PNG",
    mode: str = "RGB",
) -> bytes:
    img = Image.new(mode, (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_tag_read_write_and_album_art(tmp_path: Path) -> None:
    mp3_path = _create_dummy_mp3(tmp_path / "01_test.mp3")

    # Initially has no ID3 tags
    initial = read_track(mp3_path)
    assert initial.title == ""
    assert not initial.has_album_art

    # Embed tags + oversized RGBA PNG (1400x1400 -> auto downscaled to 1000x1000 JPEG)
    big_rgba_png = _create_test_image_bytes(1400, 1400, (99, 102, 241, 255), fmt="PNG", mode="RGBA")
    patch_data = TagPatch(
        title="밤편지",
        artist="아이유 (IU)",
        album="Palette",
        album_artist="아이유",
        track_number="08/10",
        disc_number="1",
        year="2017",
        genre="K-Pop",
        composer="제휘, 김희원",
        comment="명곡",
        lyrics="이 밤 그날의 반딧불을 당신의 창 가까이 보낼게요",
        album_art_action="set",
        album_art_data=big_rgba_png,
        album_art_mime="image/jpeg",
    )
    updated = apply_tag_patch(mp3_path, patch_data)

    assert updated.title == "밤편지"
    assert updated.artist == "아이유 (IU)"
    assert updated.album == "Palette"
    assert updated.album_artist == "아이유"
    assert updated.padded_track(2) == "08"
    assert updated.year == "2017"
    assert updated.genre == "K-Pop"
    assert updated.lyrics.startswith("이 밤")
    assert updated.has_album_art is True
    assert updated.album_art_mime == "image/jpeg"
    assert updated.album_art_size == (1000, 1000)

    # Export cover to disk
    exported_jpg = export_album_art(updated, tmp_path / "exported_cover.jpg")
    assert exported_jpg.exists() and exported_jpg.stat().st_size > 1000

    # Partial TagPatch (simulating batch edit where None leaves existing fields intact)
    partial_updated = apply_tag_patch(
        mp3_path,
        TagPatch(genre="Ballad", album_art_action="keep"),
    )
    assert partial_updated.title == "밤편지"  # preserved!
    assert partial_updated.genre == "Ballad"  # updated!
    assert partial_updated.has_album_art is True  # preserved!

    # Clear cover art
    cleared = apply_tag_patch(mp3_path, TagPatch(album_art_action="clear"))
    assert cleared.has_album_art is False


def test_korean_mojibake_detection_and_repair(tmp_path: Path) -> None:
    # Simulate legacy CP949 bytes stored inside ISO-8859-1 (encoding=0) ID3 frames
    garbled_artist = "아이유".encode("cp949").decode("latin-1")
    garbled_title = "봄날의 기억".encode("cp949").decode("latin-1")
    garbled_album = "꽃갈피".encode("cp949").decode("latin-1")

    assert detect_korean_mojibake(garbled_artist) is True
    fixed_str, ok = try_fix_korean_mojibake(garbled_title)
    assert ok is True and fixed_str == "봄날의 기억"

    # Must NOT falsely trigger on valid Western European accented artists!
    assert detect_korean_mojibake("Beyoncé") is False
    assert detect_korean_mojibake("Björk") is False
    assert detect_korean_mojibake("Sigur Rós") is False

    mp3_path = _create_dummy_mp3(tmp_path / "legacy_kor.mp3")
    tags = ID3()
    tags.add(TIT2(encoding=0, text=[garbled_title]))
    tags.add(TPE1(encoding=0, text=[garbled_artist]))
    tags.add(TALB(encoding=0, text=[garbled_album]))
    tags.save(mp3_path, v2_version=3)

    tr_before = read_track(mp3_path)
    assert tr_before.has_mojibake_suspect is True

    tr_after, changed = fix_track_mojibake(mp3_path)
    assert changed is True
    assert tr_after.title == "봄날의 기억"
    assert tr_after.artist == "아이유"
    assert tr_after.album == "꽃갈피"
    assert tr_after.has_mojibake_suspect is False


def test_filename_tag_inference_and_appledouble_skip(tmp_path: Path) -> None:
    album_dir = tmp_path / "[2022] NewJeans 1st EP"
    f1 = _create_dummy_mp3(album_dir / "01 - NewJeans - Attention.mp3")
    _create_dummy_mp3(album_dir / "._01 - NewJeans - Attention.mp3")  # macOS AppleDouble junk

    found = scan_mp3_files([tmp_path], recursive=True)
    assert len(found) == 1
    assert found[0] == f1.resolve()

    tr = read_track(f1)
    patch_auto = infer_tags_from_filename(f1, pattern="auto", only_fill_empty=True, existing=tr)
    assert patch_auto.track_number == "01"
    assert patch_auto.artist == "NewJeans"
    assert patch_auto.title == "Attention"
    assert patch_auto.year == "2022"
    assert patch_auto.album == "NewJeans 1st EP"


def test_folder_organization_dryrun_collisions_cover_and_undo(tmp_path: Path) -> None:
    inbox = tmp_path / "unorganized"
    out_root = tmp_path / "MusicLibrary"
    history_json = tmp_path / "history.json"

    cover_png = _create_test_image_bytes(500, 500, (16, 185, 129))

    # Track 1 & Track 2 (same album, with forbidden chars in title "What? / Yes: Vol. 1.")
    m1 = _create_dummy_mp3(inbox / "sub1" / "raw_a.mp3")
    apply_tag_patch(
        m1,
        TagPatch(
            title="Love Wins All?",
            artist="아이유 (feat. V)",
            album_artist="아이유",
            album="The Winning.",
            track_number="1",
            year="2024",
            album_art_action="set",
            album_art_data=cover_png,
        ),
    )

    # Intentional duplicate metadata in same batch to verify intra-batch collision auto-renaming!
    m2 = _create_dummy_mp3(inbox / "sub2" / "raw_a_dup.mp3")
    apply_tag_patch(
        m2,
        TagPatch(
            title="Love Wins All?",
            artist="아이유",
            album_artist="아이유",
            album="The Winning.",
            track_number="1",
            year="2024",
        ),
    )

    # Track 3 with missing year and missing track number -> verify smart cleanup of "[{year}]" and "{track} - "
    m3 = _create_dummy_mp3(inbox / "sub2" / "single_song.mp3")
    apply_tag_patch(
        m3,
        TagPatch(
            title="밤양갱",
            artist="비비 (BIBI)",
            album="밤양갱",
        ),
    )

    tracks = [read_track(p) for p in (m1, m2, m3)]
    rule = OrganizeRule(
        base_output_dir=out_root,
        pattern="{album_artist}/[{year}] {album}/{track} - {title}",
        mode="move",
        conflict_policy="rename",
        save_folder_cover=True,
        remove_empty_source_dirs=True,
    )

    # Check smart relative path rendering on missing year/track + trailing dot removal
    assert sanitize_segment("The Winning.") == "The Winning"
    rel3 = render_relative_path(tracks[2], rule)
    assert rel3 == Path("비비 (BIBI)") / "밤양갱" / "밤양갱.mp3"

    plan = build_organize_plan(tracks, rule)
    assert len(plan) == 3
    assert plan[0].status == "ready"
    assert plan[1].status == "conflict_renamed"
    assert plan[1].target_path.name == "01 - Love Wins All_ (2).mp3"
    assert plan[2].status == "ready"

    batch, path_map, errors = execute_organize_plan(
        plan,
        rule,
        source_roots=[inbox],
        history_file=history_json,
    )
    assert not errors
    assert len(batch.items) == 3
    assert len(path_map) == 3

    # Destination files & auto-exported cover.jpg exist; empty sub1/sub2 removed
    expected_album_dir = out_root / "아이유" / "[2024] The Winning"
    assert (expected_album_dir / "01 - Love Wins All_.mp3").exists()
    assert (expected_album_dir / "01 - Love Wins All_ (2).mp3").exists()
    assert (expected_album_dir / "cover.jpg").exists()
    assert not (inbox / "sub1").exists()
    assert not (inbox / "sub2").exists()

    # Now perform 1-click Undo / Rollback!
    saved_batches = load_history(history_json)
    assert len(saved_batches) == 1 and not saved_batches[0].undone

    restored_cnt, undo_errors, restored_map = undo_history_batch(batch.batch_id, history_json)
    assert not undo_errors
    assert restored_cnt == 3
    assert len(restored_map) == 3

    # Original files restored, auto-created cover.jpg and album directories cleaned up!
    assert m1.exists() and m2.exists() and m3.exists()
    assert not (expected_album_dir / "cover.jpg").exists()
    assert not expected_album_dir.exists()
    assert load_history(history_json)[0].undone is True


def test_online_search_scoring_and_mocked_auto_match(tmp_path: Path) -> None:
    mp3_path = _create_dummy_mp3(tmp_path / "01 - 아이유 - 밤편지 [Official Audio].mp3")
    tr = read_track(mp3_path)
    q = build_track_query(tr)
    assert "아이유" in q and "밤편지" in q and "Official" not in q

    good_cand = OnlineMatch(
        source="iTunes (KR)",
        title="밤편지",
        artist="아이유",
        album="Palette",
        album_artist="아이유",
        track_number="8",
        total_tracks="10",
        year="2017",
        genre="K-Pop",
        artwork_thumb_url="https://example.com/300x300bb.jpg",
        artwork_highres_url="https://example.com/1000x1000bb.jpg",
    )
    score = compute_similarity_score(tr, good_cand)
    assert score > 0.6

    fake_cover = _create_test_image_bytes(600, 600)
    with (
        patch("core.online_search.search_itunes", return_value=[good_cand]),
        patch("core.online_search.download_image_bytes", return_value=fake_cover),
    ):
        best, art = find_best_online_match(tr)
        assert best is not None
        assert best.album == "Palette"
        assert art == fake_cover


def test_pyside6_gui_batch_edit_and_dialogs(qapp, tmp_path: Path) -> None:
    music_dir = tmp_path / "gui_music"
    p1 = _create_dummy_mp3(music_dir / "01 - Track One.mp3")
    p2 = _create_dummy_mp3(music_dir / "02 - Track Two.mp3")
    apply_tag_patch(p1, TagPatch(title="첫 번째 곡", artist="테스트 밴드"))
    apply_tag_patch(p2, TagPatch(title="두 번째 곡", artist="테스트 밴드"))

    win = MainWindow(history_file=tmp_path / "gui_history.json")
    win.load_paths_sync([music_dir], replace_existing=True)

    assert win.track_table.rowCount() == 2

    # Select BOTH rows to test Multi-Track Batch Editing
    win.track_table.selectAll()
    selected = win.get_selected_tracks()
    assert len(selected) == 2

    # Common artist is populated, differing titles remain empty with placeholder
    assert win.f_artist.text() == "테스트 밴드"
    assert win.f_title.text() == ""

    # Edit only Album and Year + load cover art -> individual titles must stay intact!
    win.f_album.setText("First Studio Album")
    win.f_year.setText("2026")
    cover_file = tmp_path / "sample_cover.png"
    cover_file.write_bytes(_create_test_image_bytes(600, 600, (236, 72, 153)))
    win._load_cover_from_path(cover_file)

    win.save_editor_changes()

    t1_after = read_track(p1)
    t2_after = read_track(p2)
    assert t1_after.title == "첫 번째 곡"
    assert t2_after.title == "두 번째 곡"
    assert t1_after.album == "First Studio Album" and t2_after.album == "First Studio Album"
    assert t1_after.year == "2026" and t2_after.year == "2026"
    assert t1_after.has_album_art and t2_after.has_album_art

    # Instantiate preview dialogs headlessly to verify zero Qt layout/runtime errors
    org_dlg = OrganizePreviewDialog([t1_after, t2_after], default_output_dir=music_dir, parent=win)
    assert len(org_dlg.current_plan) == 2
    org_dlg.close()

    fn_dlg = FilenameToTagDialog([t1_after, t2_after], parent=win)
    assert fn_dlg.table.rowCount() == 2
    fn_dlg.close()

    undo_dlg = UndoHistoryDialog(history_file=tmp_path / "gui_history.json", parent=win)
    undo_dlg.close()
    win.close()
