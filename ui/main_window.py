from __future__ import annotations

import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.models import OnlineMatch, TagPatch, TrackInfo
from core.online_search import find_best_online_match
from core.organizer import DEFAULT_HISTORY_PATH, execute_organize_plan
from core.tag_manager import (
    apply_tag_patch,
    export_album_art,
    fix_track_mojibake,
    prepare_album_art,
    read_track,
    scan_mp3_files,
)
from ui.dialogs import (
    FilenameToTagDialog,
    OnlineSearchDialog,
    OrganizePreviewDialog,
    UndoHistoryDialog,
)
from ui.widgets import AlbumArtDropWidget

GENRE_PRESETS = [
    "",
    "K-Pop",
    "Ballad",
    "Pop",
    "R&B/Soul",
    "Hip-Hop/Rap",
    "Rock",
    "Indie",
    "Dance/Electronic",
    "OST/Soundtrack",
    "Jazz",
    "Classical",
    "Acoustic",
    "Trot",
]


class _ScanWorker(QThread):
    progress = Signal(int, int, str)
    finished_tracks = Signal(list)

    def __init__(self, raw_paths: Sequence[Path]) -> None:
        super().__init__()
        self.raw_paths = list(raw_paths)

    def run(self) -> None:
        mp3_paths = scan_mp3_files(self.raw_paths, recursive=True)
        total = len(mp3_paths)
        loaded: List[TrackInfo] = []
        for idx, p in enumerate(mp3_paths, start=1):
            self.progress.emit(idx, total, p.name)
            loaded.append(read_track(p))
        self.finished_tracks.emit(loaded)


class _BatchAutoMatchWorker(QThread):
    progress = Signal(int, int, str)
    finished_updates = Signal(list, int)

    def __init__(self, tracks: Sequence[TrackInfo]) -> None:
        super().__init__()
        self.tracks = list(tracks)

    def run(self) -> None:
        updated: List[TrackInfo] = []
        matched_count = 0
        total = len(self.tracks)

        for idx, tr in enumerate(self.tracks, start=1):
            self.progress.emit(idx, total, tr.file_path.name)
            try:
                best, cover_bytes = find_best_online_match(tr, min_score=0.45, fetch_cover=True)
            except Exception:
                best, cover_bytes = None, None

            if best is None:
                continue

            patch = TagPatch(
                title=best.title or None,
                artist=best.artist or None,
                album=best.album or None,
                album_artist=best.album_artist or best.artist or None,
                track_number=best.formatted_track or tr.track_number or None,
                disc_number=best.disc_number or tr.disc_number or None,
                year=best.year or tr.year or None,
                genre=best.genre or tr.genre or None,
            )
            if cover_bytes:
                patch.album_art_action = "set"
                patch.album_art_data = cover_bytes
                patch.album_art_mime = "image/jpeg"

            try:
                new_tr = apply_tag_patch(tr.file_path, patch)
                updated.append(new_tr)
                matched_count += 1
            except Exception:
                continue

        self.finished_updates.emit(updated, matched_count)


class _NumericTrackItem(QTableWidgetItem):
    """Table item that sorts track numbers numerically (1, 2, 10 instead of 1, 10, 2)."""

    def __lt__(self, other: QTableWidgetItem) -> bool:
        def parse_num(val: str) -> int:
            part = val.split("/")[0].strip()
            return int(part) if part.isdigit() else 999999

        return parse_num(self.text()) < parse_num(other.text())


class MainWindow(QMainWindow):
    """Main desktop GUI window for Smart MP3 Tag & Album Organizer."""

    def __init__(self, history_file: Path = DEFAULT_HISTORY_PATH) -> None:
        super().__init__()
        self.history_file = history_file
        self.tracks_by_path: Dict[str, TrackInfo] = {}
        self.source_roots: List[Path] = []

        self._active_filter: Tuple[str, str] = ("all", "")
        self._loading_editor: bool = False
        self._dirty_fields: Set[str] = set()
        self._pending_art_action: str = "keep"  # "keep" | "set" | "clear"
        self._pending_art_bytes: Optional[bytes] = None
        self._pending_art_mime: str = "image/jpeg"

        self._scan_worker: Optional[_ScanWorker] = None
        self._match_worker: Optional[_BatchAutoMatchWorker] = None

        self.setWindowTitle("Smart MP3 Organizer — 자동 폴더 분류 · 앨범별 정리 · ID3 태그 & 앨범아트 편집기")
        self.resize(1380, 840)
        self.setAcceptDrops(True)

        self._build_ui()
        self._bind_shortcuts()
        self._refresh_all_views()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 1. Top Toolbar
        toolbar = QFrame()
        toolbar.setObjectName("TopToolbar")
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(14, 10, 14, 10)
        tb_layout.setSpacing(8)

        open_dir_btn = QPushButton("📂 음악 폴더 열기")
        open_dir_btn.setObjectName("PrimaryBtn")
        open_dir_btn.clicked.connect(self.prompt_open_folder)

        add_files_btn = QPushButton("🎵 MP3 추가")
        add_files_btn.clicked.connect(self.prompt_add_files)

        reload_btn = QPushButton("🔄 새로고침")
        reload_btn.clicked.connect(self.reload_loaded_tracks)

        fn_tag_btn = QPushButton("✨ 파일명→태그 추출")
        fn_tag_btn.clicked.connect(self.open_filename_to_tag_dialog)

        self.mojibake_btn = QPushButton("🔧 깨진 한글 복구")
        self.mojibake_btn.clicked.connect(self.repair_mojibake_tracks)

        auto_online_btn = QPushButton("🌐 선택곡 자동매칭")
        auto_online_btn.setToolTip("선택한 곡들의 태그와 1000x1000 고화질 앨범아트를 온라인에서 자동으로 찾아 적용합니다.")
        auto_online_btn.clicked.connect(self.auto_match_selected_tracks)

        organize_btn = QPushButton("📁 자동 폴더 분류 / 앨범 정리")
        organize_btn.setObjectName("AccentGreenBtn")
        organize_btn.clicked.connect(lambda: self.open_organize_dialog(only_selected=False))

        undo_btn = QPushButton("↩️ 실행 취소 / 히스토리")
        undo_btn.clicked.connect(self.open_undo_history_dialog)

        for btn in (
            open_dir_btn,
            add_files_btn,
            reload_btn,
            fn_tag_btn,
            self.mojibake_btn,
            auto_online_btn,
        ):
            tb_layout.addWidget(btn)

        tb_layout.addStretch(1)
        tb_layout.addWidget(organize_btn)
        tb_layout.addWidget(undo_btn)
        main_layout.addWidget(toolbar)

        # 2. Search & Status Summary Bar
        sub_bar = QWidget()
        sb_layout = QHBoxLayout(sub_bar)
        sb_layout.setContentsMargins(14, 8, 14, 6)
        sb_layout.setSpacing(10)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("🔍 제목, 아티스트, 앨범, 장르, 파일명으로 실시간 검색... (폴더나 MP3 파일을 창에 드래그 앤 드롭해도 열립니다)")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._populate_track_table)

        self.stats_badge = QLabel("폴더를 열어 MP3 파일을 불러오세요")
        self.stats_badge.setObjectName("BadgeInfo")

        sb_layout.addWidget(self.search_edit, 1)
        sb_layout.addWidget(self.stats_badge)
        main_layout.addWidget(sub_bar)

        # 3. Main 3-Pane Splitter
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setContentsMargins(12, 4, 12, 8)

        # Left Pane: Smart Filter & Album/Artist Tree
        self.nav_tree = QTreeWidget()
        self.nav_tree.setHeaderLabels(["라이브러리 & 앨범 분류"])
        self.nav_tree.setMinimumWidth(230)
        self.nav_tree.itemSelectionChanged.connect(self._on_nav_tree_selected)
        splitter.addWidget(self.nav_tree)

        # Center Pane: Track Table
        self.track_table = QTableWidget(0, 11)
        self.track_table.setHorizontalHeaderLabels(
            [
                "커버",
                "트랙",
                "제목",
                "아티스트",
                "앨범",
                "앨범 아티스트",
                "연도",
                "장르",
                "길이",
                "음질",
                "파일명",
            ]
        )
        self.track_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.track_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.track_table.setEditTriggers(QAbstractItemView.EditTriggers.NoEditTriggers)
        self.track_table.setAlternatingRowColors(True)
        self.track_table.setSortingEnabled(True)
        self.track_table.verticalHeader().setVisible(False)
        self.track_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.track_table.customContextMenuRequested.connect(self._show_table_context_menu)
        self.track_table.itemSelectionChanged.connect(self._on_track_selection_changed)

        hh = self.track_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        self.track_table.setColumnWidth(2, 185)
        self.track_table.setColumnWidth(3, 130)
        self.track_table.setColumnWidth(4, 155)
        self.track_table.setColumnWidth(5, 115)
        self.track_table.setColumnWidth(6, 58)
        self.track_table.setColumnWidth(7, 90)
        self.track_table.setColumnWidth(8, 58)
        self.track_table.setColumnWidth(9, 78)
        hh.setStretchLastSection(True)
        splitter.addWidget(self.track_table)

        # Right Pane: Card with Scrollable Form + Always-Visible Sticky Save Bar
        editor_outer = QFrame()
        editor_outer.setObjectName("CardPanel")
        editor_outer.setMinimumWidth(345)
        editor_outer.setMaximumWidth(410)
        outer_layout = QVBoxLayout(editor_outer)
        outer_layout.setContentsMargins(10, 10, 10, 10)
        outer_layout.setSpacing(8)

        self.editor_mode_label = QLabel("편집할 곡을 목록에서 선택하세요")
        self.editor_mode_label.setObjectName("BadgeInfo")
        self.editor_mode_label.setWordWrap(True)
        outer_layout.addWidget(self.editor_mode_label)

        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.Shape.NoFrame)

        scroll_body = QWidget()
        scroll_body.setStyleSheet("background: transparent;")
        ed_layout = QVBoxLayout(scroll_body)
        ed_layout.setContentsMargins(4, 2, 6, 4)
        ed_layout.setSpacing(9)

        # Album Art Widget + Buttons
        self.art_widget = AlbumArtDropWidget(size=172)
        self.art_widget.clicked.connect(self.prompt_select_cover_image)
        self.art_widget.image_file_dropped.connect(self._load_cover_from_path)
        ed_layout.addWidget(self.art_widget, alignment=Qt.AlignmentFlag.AlignCenter)

        art_btn_grid = QGridLayout()
        art_btn_grid.setSpacing(6)
        self.btn_load_art = QPushButton("🖼️ 이미지 변경")
        self.btn_load_art.clicked.connect(self.prompt_select_cover_image)

        self.btn_online_art = QPushButton("🌐 온라인 검색")
        self.btn_online_art.setObjectName("PrimaryBtn")
        self.btn_online_art.clicked.connect(self.open_online_search_for_selected)

        self.btn_export_art = QPushButton("💾 커버 추출")
        self.btn_export_art.clicked.connect(self.export_selected_cover)

        self.btn_clear_art = QPushButton("🗑️ 커버 삭제")
        self.btn_clear_art.clicked.connect(self.mark_clear_cover)

        art_btn_grid.addWidget(self.btn_load_art, 0, 0)
        art_btn_grid.addWidget(self.btn_online_art, 0, 1)
        art_btn_grid.addWidget(self.btn_export_art, 1, 0)
        art_btn_grid.addWidget(self.btn_clear_art, 1, 1)
        ed_layout.addLayout(art_btn_grid)

        # ID3 Tag Form
        form = QFormLayout()
        form.setSpacing(6)
        form.setContentsMargins(0, 2, 0, 2)

        self.f_title = QLineEdit()
        self.f_artist = QLineEdit()
        self.f_album = QLineEdit()
        self.f_album_artist = QLineEdit()

        track_row = QHBoxLayout()
        track_row.setSpacing(6)
        self.f_track = QLineEdit()
        self.f_track.setPlaceholderText("예: 01 또는 1/12")
        self.btn_auto_track = QPushButton("자동번호")
        self.btn_auto_track.setToolTip("선택된 곡들에 현재 표시 순서대로 01, 02, 03... 트랙 번호를 즉시 매깁니다.")
        self.btn_auto_track.clicked.connect(self.auto_number_selected_tracks)
        track_row.addWidget(self.f_track, 1)
        track_row.addWidget(self.btn_auto_track)

        disc_year_row = QHBoxLayout()
        disc_year_row.setSpacing(6)
        self.f_disc = QLineEdit()
        self.f_disc.setPlaceholderText("디스크 (1)")
        self.f_year = QLineEdit()
        self.f_year.setPlaceholderText("연도 (2025)")
        disc_year_row.addWidget(self.f_disc, 1)
        disc_year_row.addWidget(self.f_year, 1)

        self.f_genre = QComboBox()
        self.f_genre.setEditable(True)
        self.f_genre.addItems(GENRE_PRESETS)

        self.f_composer = QLineEdit()
        self.f_comment = QLineEdit()
        self.f_lyrics = QPlainTextEdit()
        self.f_lyrics.setPlaceholderText("가사 (USLT 태그)...")
        self.f_lyrics.setFixedHeight(74)

        form.addRow("제목:", self.f_title)
        form.addRow("아티스트:", self.f_artist)
        form.addRow("앨범:", self.f_album)
        form.addRow("앨범아티스트:", self.f_album_artist)
        form.addRow("트랙 번호:", track_row)
        form.addRow("디스크/연도:", disc_year_row)
        form.addRow("장르:", self.f_genre)
        form.addRow("작곡가:", self.f_composer)
        form.addRow("코멘트:", self.f_comment)
        form.addRow("가사:", self.f_lyrics)
        ed_layout.addLayout(form)

        # Register dirty tracking signals for multi-edit accuracy
        self._field_widgets = {
            "title": self.f_title,
            "artist": self.f_artist,
            "album": self.f_album,
            "album_artist": self.f_album_artist,
            "track_number": self.f_track,
            "disc_number": self.f_disc,
            "year": self.f_year,
            "composer": self.f_composer,
            "comment": self.f_comment,
        }
        for fname, widget in self._field_widgets.items():
            widget.textChanged.connect(lambda _t, k=fname: self._mark_field_dirty(k))
        self.f_genre.editTextChanged.connect(lambda _t: self._mark_field_dirty("genre"))
        self.f_lyrics.textChanged.connect(lambda: self._mark_field_dirty("lyrics"))

        self.file_info_label = QLabel("")
        self.file_info_label.setObjectName("MutedLabel")
        self.file_info_label.setWordWrap(True)
        ed_layout.addWidget(self.file_info_label)
        ed_layout.addStretch(1)

        right_scroll.setWidget(scroll_body)
        outer_layout.addWidget(right_scroll, 1)

        # Sticky Save / Reset action buttons (always visible without scrolling!)
        save_row = QHBoxLayout()
        self.btn_save_tags = QPushButton("💾 태그 · 앨범아트 저장 (Ctrl+S)")
        self.btn_save_tags.setObjectName("PrimaryBtn")
        self.btn_save_tags.clicked.connect(self.save_editor_changes)

        self.btn_reset_tags = QPushButton("되돌리기")
        self.btn_reset_tags.clicked.connect(self._on_track_selection_changed)

        save_row.addWidget(self.btn_save_tags, 2)
        save_row.addWidget(self.btn_reset_tags, 1)
        outer_layout.addLayout(save_row)

        splitter.addWidget(editor_outer)

        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 7)
        splitter.setStretchFactor(2, 3)
        splitter.setSizes([240, 770, 360])
        main_layout.addWidget(splitter, 1)

        # 4. Bottom Status & Progress Bar
        bottom_bar = QFrame()
        bottom_bar.setObjectName("TopToolbar")
        bb_layout = QHBoxLayout(bottom_bar)
        bb_layout.setContentsMargins(14, 6, 14, 6)

        self.status_msg = QLabel("준비 완료 — 음악 폴더를 열거나 MP3 파일을 이 창으로 드래그하세요.")
        self.status_msg.setObjectName("MutedLabel")
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedWidth(260)
        self.progress_bar.setVisible(False)

        bb_layout.addWidget(self.status_msg, 1)
        bb_layout.addWidget(self.progress_bar)
        main_layout.addWidget(bottom_bar)

        self._set_editor_enabled(False)

    def _bind_shortcuts(self) -> None:
        save_sc = QShortcut(QKeySequence.StandardKey.Save, self)
        save_sc.activated.connect(self.save_editor_changes)

        open_sc = QShortcut(QKeySequence.StandardKey.Open, self)
        open_sc.activated.connect(self.prompt_open_folder)

    # ------------------------------------------------------------------
    # Drag & Drop MP3 Files / Directories onto Main Window
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    p = Path(url.toLocalFile())
                    if p.is_dir() or p.suffix.lower() == ".mp3":
                        event.acceptProposedAction()
                        return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        dropped_paths: List[Path] = []
        for url in event.mimeData().urls():
            if url.isLocalFile():
                p = Path(url.toLocalFile())
                if p.is_dir() or p.suffix.lower() == ".mp3":
                    dropped_paths.append(p)
        if dropped_paths:
            event.acceptProposedAction()
            self.load_paths(dropped_paths, replace_existing=False)
        else:
            event.ignore()

    # ------------------------------------------------------------------
    # Loading & Scanning MP3s
    # ------------------------------------------------------------------
    def prompt_open_folder(self) -> None:
        start_dir = str(self.source_roots[0]) if self.source_roots else str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "분석할 MP3 음악 폴더 선택", start_dir)
        if chosen:
            p = Path(chosen).resolve()
            self.source_roots = [p]
            self.load_paths([p], replace_existing=True)

    def prompt_add_files(self) -> None:
        start_dir = str(self.source_roots[0]) if self.source_roots else str(Path.home())
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "추가할 MP3 파일 선택",
            start_dir,
            "MP3 Audio Files (*.mp3 *.MP3)",
        )
        if files:
            paths = [Path(f).resolve() for f in files]
            self.load_paths(paths, replace_existing=False)

    def reload_loaded_tracks(self) -> None:
        if self.source_roots:
            self.load_paths(self.source_roots, replace_existing=True)
        elif self.tracks_by_path:
            existing_paths = [tr.file_path for tr in self.tracks_by_path.values() if tr.file_path.exists()]
            self.load_paths(existing_paths, replace_existing=True)

    def load_paths(self, paths: Sequence[Path], replace_existing: bool = False) -> None:
        if self._scan_worker and self._scan_worker.isRunning():
            return

        if replace_existing:
            self.tracks_by_path.clear()

        for p in paths:
            rp = Path(p).resolve()
            root_dir = rp if rp.is_dir() else rp.parent
            if root_dir not in self.source_roots:
                self.source_roots.append(root_dir)

        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, 0)
        self.status_msg.setText("MP3 파일 검색 및 태그 분석 준비 중...")

        self._scan_worker = _ScanWorker(paths)
        self._scan_worker.progress.connect(self._on_scan_progress)
        self._scan_worker.finished_tracks.connect(self._on_scan_finished)
        self._scan_worker.start()

    def load_paths_sync(self, paths: Sequence[Path], replace_existing: bool = True) -> None:
        """Synchronous loader helper useful for automated tests and immediate CLI startup paths."""
        if replace_existing:
            self.tracks_by_path.clear()
        for p in paths:
            rp = Path(p).resolve()
            root_dir = rp if rp.is_dir() else rp.parent
            if root_dir not in self.source_roots:
                self.source_roots.append(root_dir)
        mp3s = scan_mp3_files(paths, recursive=True)
        for mp3 in mp3s:
            tr = read_track(mp3)
            self.tracks_by_path[str(tr.file_path)] = tr
        self._refresh_all_views()

    def _on_scan_progress(self, idx: int, total: int, filename: str) -> None:
        self.progress_bar.setRange(0, max(1, total))
        self.progress_bar.setValue(idx)
        self.status_msg.setText(f"MP3 분석 중... ({idx}/{total}) — {filename}")

    def _on_scan_finished(self, tracks: List[TrackInfo]) -> None:
        self.progress_bar.setVisible(False)
        for tr in tracks:
            self.tracks_by_path[str(tr.file_path)] = tr
        self._refresh_all_views()
        self.status_msg.setText(f"총 {len(self.tracks_by_path)}곡의 MP3 파일 분석이 완료되었습니다.")

    # ------------------------------------------------------------------
    # Navigation Tree, Filtering & Track Table Rendering
    # ------------------------------------------------------------------
    def _refresh_all_views(self, preserve_selected_paths: Optional[Set[str]] = None) -> None:
        if preserve_selected_paths is None:
            preserve_selected_paths = {str(t.file_path) for t in self.get_selected_tracks()}

        all_tracks = list(self.tracks_by_path.values())
        total = len(all_tracks)
        missing_tags = sum(1 for t in all_tracks if t.is_missing_core_tags)
        no_cover = sum(1 for t in all_tracks if not t.has_album_art)
        mojibake_cnt = sum(1 for t in all_tracks if t.has_mojibake_suspect)

        albums_map: Dict[str, List[TrackInfo]] = defaultdict(list)
        artists_map: Dict[str, List[TrackInfo]] = defaultdict(list)
        for t in all_tracks:
            albums_map[t.display_album].append(t)
            artists_map[t.display_artist].append(t)

        if total == 0:
            self.stats_badge.setText("불러온 MP3 없음")
        else:
            self.stats_badge.setText(
                f"전체 {total}곡 · 앨범 {len(albums_map)}개 · 태그누락 {missing_tags}곡 · 커버없음 {no_cover}곡 · 한글깨짐 {mojibake_cnt}곡"
            )

        if mojibake_cnt > 0:
            self.mojibake_btn.setText(f"🔧 깨진 한글 복구 ({mojibake_cnt})")
            self.mojibake_btn.setObjectName("WarnBtn")
        else:
            self.mojibake_btn.setText("🔧 깨진 한글 복구")
            self.mojibake_btn.setObjectName("")
        self.mojibake_btn.style().unpolish(self.mojibake_btn)
        self.mojibake_btn.style().polish(self.mojibake_btn)

        # Rebuild Navigation Tree
        self.nav_tree.blockSignals(True)
        self.nav_tree.clear()

        all_item = QTreeWidgetItem([f"🎵 전체 음악 ({total})"])
        all_item.setData(0, Qt.ItemDataRole.UserRole, ("all", ""))
        self.nav_tree.addTopLevelItem(all_item)

        status_root = QTreeWidgetItem(["🔍 상태별 빠른 점검"])
        status_root.setData(0, Qt.ItemDataRole.UserRole, ("all", ""))
        for label, fkey in (
            (f"⚠️ 필수 태그 누락 ({missing_tags})", "missing_tags"),
            (f"🖼️ 앨범아트 없음 ({no_cover})", "no_cover"),
            (f"🔤 한글 깨짐 의심 ({mojibake_cnt})", "mojibake"),
        ):
            child = QTreeWidgetItem([label])
            child.setData(0, Qt.ItemDataRole.UserRole, (fkey, ""))
            status_root.addChild(child)
        self.nav_tree.addTopLevelItem(status_root)

        album_root = QTreeWidgetItem([f"💿 앨범별 보기 ({len(albums_map)})"])
        album_root.setData(0, Qt.ItemDataRole.UserRole, ("all", ""))
        for alb_name in sorted(albums_map.keys(), key=lambda s: s.lower()):
            alb_tracks = albums_map[alb_name]
            rep_artist = alb_tracks[0].display_artist
            node = QTreeWidgetItem([f"💿 {alb_name} — {rep_artist} ({len(alb_tracks)})"])
            node.setData(0, Qt.ItemDataRole.UserRole, ("album", alb_name))
            album_root.addChild(node)
        self.nav_tree.addTopLevelItem(album_root)

        artist_root = QTreeWidgetItem([f"🎤 아티스트별 보기 ({len(artists_map)})"])
        artist_root.setData(0, Qt.ItemDataRole.UserRole, ("all", ""))
        for art_name in sorted(artists_map.keys(), key=lambda s: s.lower()):
            art_tracks = artists_map[art_name]
            node = QTreeWidgetItem([f"🎤 {art_name} ({len(art_tracks)})"])
            node.setData(0, Qt.ItemDataRole.UserRole, ("artist", art_name))
            artist_root.addChild(node)
        self.nav_tree.addTopLevelItem(artist_root)

        status_root.setExpanded(True)
        album_root.setExpanded(True)
        self.nav_tree.blockSignals(False)

        self._populate_track_table(preserve_selected_paths=preserve_selected_paths)

    def _on_nav_tree_selected(self) -> None:
        items = self.nav_tree.selectedItems()
        if not items:
            self._active_filter = ("all", "")
        else:
            data = items[0].data(0, Qt.ItemDataRole.UserRole)
            if isinstance(data, tuple) and len(data) == 2:
                self._active_filter = data
            else:
                self._active_filter = ("all", "")
        self._populate_track_table()

    def _track_matches_filter(self, tr: TrackInfo) -> bool:
        ftype, fval = self._active_filter
        if ftype == "missing_tags" and not tr.is_missing_core_tags:
            return False
        if ftype == "no_cover" and tr.has_album_art:
            return False
        if ftype == "mojibake" and not tr.has_mojibake_suspect:
            return False
        if ftype == "album" and tr.display_album != fval:
            return False
        if ftype == "artist" and tr.display_artist != fval:
            return False

        q = self.search_edit.text().strip().lower()
        if q:
            haystack = " ".join(
                [
                    tr.title,
                    tr.artist,
                    tr.album,
                    tr.album_artist,
                    tr.genre,
                    tr.year,
                    tr.file_path.name,
                ]
            ).lower()
            if q not in haystack:
                return False
        return True

    def _populate_track_table(self, preserve_selected_paths: Optional[Set[str]] = None) -> None:
        if not isinstance(preserve_selected_paths, set):
            preserve_selected_paths = {str(t.file_path) for t in self.get_selected_tracks()}

        filtered = [t for t in self.tracks_by_path.values() if self._track_matches_filter(t)]
        filtered.sort(
            key=lambda t: (
                t.display_album.lower(),
                int(t.padded_disc() or "0") if (t.padded_disc() or "0").isdigit() else 0,
                int(t.padded_track(0) or "9999") if (t.padded_track(0) or "9999").isdigit() else 9999,
                t.file_path.name.lower(),
            )
        )

        was_sorting = self.track_table.isSortingEnabled()
        self.track_table.setSortingEnabled(False)
        self.track_table.blockSignals(True)
        self.track_table.setRowCount(len(filtered))

        rows_to_select: List[int] = []
        for r, tr in enumerate(filtered):
            key = str(tr.file_path)
            badge = "🖼️" if tr.has_album_art else "—"
            if tr.has_mojibake_suspect:
                badge += " 🔤"

            c0 = QTableWidgetItem(badge)
            c0.setData(Qt.ItemDataRole.UserRole, key)
            c0.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            c1 = _NumericTrackItem(tr.track_number)
            c1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            c2 = QTableWidgetItem(tr.title or f"({tr.file_path.stem})")
            if not tr.title:
                c2.setForeground(QColor("#94a3b8"))
            elif tr.has_mojibake_suspect:
                c2.setForeground(QColor("#fbbf24"))

            c3 = QTableWidgetItem(tr.artist)
            c4 = QTableWidgetItem(tr.album)
            c5 = QTableWidgetItem(tr.album_artist)

            c6 = QTableWidgetItem(tr.year)
            c6.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            c7 = QTableWidgetItem(tr.genre)

            c8 = QTableWidgetItem(tr.formatted_duration)
            c8.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            c9 = QTableWidgetItem(f"{tr.bitrate_kbps} kbps" if tr.bitrate_kbps else "-")
            c9.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            c10 = QTableWidgetItem(tr.file_path.name)
            c10.setToolTip(str(tr.file_path))

            for col_idx, cell in enumerate((c0, c1, c2, c3, c4, c5, c6, c7, c8, c9, c10)):
                self.track_table.setItem(r, col_idx, cell)

            if key in preserve_selected_paths:
                rows_to_select.append(r)

        self.track_table.blockSignals(False)
        self.track_table.setSortingEnabled(was_sorting)

        if rows_to_select:
            self.track_table.blockSignals(True)
            for r in rows_to_select:
                self.track_table.selectRow(r)
            self.track_table.blockSignals(False)

        self._on_track_selection_changed()

    def get_selected_tracks(self) -> List[TrackInfo]:
        """Return TrackInfo objects currently selected in the table, preserving visible row order."""
        selection_model = self.track_table.selectionModel()
        if not selection_model:
            return []
        rows = sorted(idx.row() for idx in selection_model.selectedRows())
        selected: List[TrackInfo] = []
        for r in rows:
            item0 = self.track_table.item(r, 0)
            if item0 is None:
                continue
            key = str(item0.data(Qt.ItemDataRole.UserRole) or "")
            tr = self.tracks_by_path.get(key)
            if tr is not None:
                selected.append(tr)
        return selected

    def get_visible_tracks(self) -> List[TrackInfo]:
        visible: List[TrackInfo] = []
        for r in range(self.track_table.rowCount()):
            item0 = self.track_table.item(r, 0)
            if item0:
                tr = self.tracks_by_path.get(str(item0.data(Qt.ItemDataRole.UserRole) or ""))
                if tr:
                    visible.append(tr)
        return visible

    # ------------------------------------------------------------------
    # Right-Side Tag & Album Art Editor (Single & Multi-Track Batch Mode)
    # ------------------------------------------------------------------
    def _set_editor_enabled(self, enabled: bool) -> None:
        for w in (
            self.art_widget,
            self.btn_load_art,
            self.btn_online_art,
            self.btn_export_art,
            self.btn_clear_art,
            self.f_title,
            self.f_artist,
            self.f_album,
            self.f_album_artist,
            self.f_track,
            self.btn_auto_track,
            self.f_disc,
            self.f_year,
            self.f_genre,
            self.f_composer,
            self.f_comment,
            self.f_lyrics,
            self.btn_save_tags,
            self.btn_reset_tags,
        ):
            w.setEnabled(enabled)

    def _mark_field_dirty(self, field_name: str) -> None:
        if not self._loading_editor:
            self._dirty_fields.add(field_name)

    def _on_track_selection_changed(self) -> None:
        selected = self.get_selected_tracks()
        self._loading_editor = True
        self._dirty_fields.clear()
        self._pending_art_action = "keep"
        self._pending_art_bytes = None

        if not selected:
            self._set_editor_enabled(False)
            self.editor_mode_label.setObjectName("BadgeInfo")
            self.editor_mode_label.setText("편집할 곡을 목록에서 선택하세요 (Shift/Ctrl 다중 선택 지원)")
            self.art_widget.clear_preview()
            for w in self._field_widgets.values():
                w.clear()
                w.setPlaceholderText("")
            self.f_genre.setCurrentText("")
            self.f_lyrics.setPlainText("")
            self.file_info_label.setText("")
            self._loading_editor = False
            return

        self._set_editor_enabled(True)

        if len(selected) == 1:
            tr = selected[0]
            self.editor_mode_label.setObjectName("BadgeInfo")
            self.editor_mode_label.setText(f"🎵 단일 곡 편집: {tr.file_path.name}")

            for fname, widget in self._field_widgets.items():
                widget.setPlaceholderText("")
                widget.setText(getattr(tr, fname, ""))

            self.f_genre.lineEdit().setPlaceholderText("")
            self.f_genre.setCurrentText(tr.genre)
            self.f_lyrics.setPlaceholderText("가사 (USLT 태그)...")
            self.f_lyrics.setPlainText(tr.lyrics)

            if tr.has_album_art and tr.album_art_data:
                self.art_widget.set_cover_bytes(
                    tr.album_art_data,
                    mime=tr.album_art_mime,
                    dimensions=tr.album_art_size,
                )
                self.btn_export_art.setEnabled(True)
            else:
                self.art_widget.clear_preview()
                self.btn_export_art.setEnabled(False)

            self.file_info_label.setText(
                f"경로: {tr.file_path}\n"
                f"크기: {tr.formatted_size} · 길이: {tr.formatted_duration} · "
                f"{tr.bitrate_kbps} kbps · {tr.sample_rate_hz} Hz"
            )
        else:
            # Multi-track Batch Edit Mode!
            self.editor_mode_label.setObjectName("BadgeBatch")
            self.editor_mode_label.setText(
                f"📚 {len(selected)}곡 일괄 편집 모드 (수정한 항목만 선택된 곡 전체에 적용)"
            )

            def populate_common(attr: str, line_edit: QLineEdit) -> None:
                vals = {getattr(t, attr, "") for t in selected}
                if len(vals) == 1:
                    line_edit.setPlaceholderText("")
                    line_edit.setText(next(iter(vals)))
                else:
                    line_edit.clear()
                    line_edit.setPlaceholderText("<여러 값 유지 — 입력 시 일괄 변경>")

            for fname, widget in self._field_widgets.items():
                populate_common(fname, widget)

            genres = {t.genre for t in selected}
            if len(genres) == 1:
                self.f_genre.lineEdit().setPlaceholderText("")
                self.f_genre.setCurrentText(next(iter(genres)))
            else:
                self.f_genre.setCurrentText("")
                self.f_genre.lineEdit().setPlaceholderText("<여러 장르 유지>")

            lyrics_set = {t.lyrics for t in selected}
            if len(lyrics_set) == 1:
                self.f_lyrics.setPlainText(next(iter(lyrics_set)))
            else:
                self.f_lyrics.setPlainText("")
                self.f_lyrics.setPlaceholderText("<각 곡의 기존 가사 유지>")

            with_art = [t for t in selected if t.has_album_art and t.album_art_data]
            if not with_art:
                self.art_widget.clear_preview(
                    "선택된 곡 모두 앨범아트 없음\n(클릭/드래그하여 일괄 삽입)",
                    f"{len(selected)}곡 미설정",
                )
                self.btn_export_art.setEnabled(False)
            elif len(with_art) == len(selected) and len({t.album_art_data for t in with_art}) == 1:
                rep = with_art[0]
                self.art_widget.set_cover_bytes(
                    rep.album_art_data,
                    mime=rep.album_art_mime,
                    dimensions=rep.album_art_size,
                    extra_note=f"{len(selected)}곡 동일",
                )
                self.btn_export_art.setEnabled(True)
            else:
                rep = with_art[0]
                self.art_widget.set_cover_bytes(
                    rep.album_art_data,
                    mime=rep.album_art_mime,
                    dimensions=rep.album_art_size,
                    extra_note=f"{len(with_art)}/{len(selected)}곡 보유",
                )
                self.btn_export_art.setEnabled(True)

            total_bytes = sum(t.file_size_bytes for t in selected)
            self.file_info_label.setText(
                f"선택된 파일: {len(selected)}곡 (총 {total_bytes / (1024 * 1024):.1f} MB)\n"
                "수정하지 않은 칸은 각 곡의 원래 태그가 안전하게 유지됩니다."
            )

        self.editor_mode_label.style().unpolish(self.editor_mode_label)
        self.editor_mode_label.style().polish(self.editor_mode_label)
        self._loading_editor = False

    def prompt_select_cover_image(self) -> None:
        if not self.get_selected_tracks():
            return
        start_dir = str(self.source_roots[0]) if self.source_roots else str(Path.home())
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "삽입할 앨범아트 이미지 선택",
            start_dir,
            "Images (*.jpg *.jpeg *.png *.webp *.bmp)",
        )
        if file_path:
            self._load_cover_from_path(Path(file_path))

    def _load_cover_from_path(self, img_path: Path) -> None:
        if not self.get_selected_tracks():
            return
        try:
            raw = img_path.read_bytes()
            norm_bytes, mime, dims = prepare_album_art(
                raw,
                prefer_jpeg=(img_path.suffix.lower() != ".png"),
            )
            self._pending_art_action = "set"
            self._pending_art_bytes = norm_bytes
            self._pending_art_mime = mime
            self.art_widget.set_cover_bytes(
                norm_bytes,
                mime=mime,
                dimensions=dims,
                extra_note="저장 대기 중",
            )
            self.status_msg.setText(
                f"새 앨범아트 준비됨 ({img_path.name}) — '태그 & 앨범아트 저장'을 누르면 반영됩니다."
            )
        except Exception as exc:
            QMessageBox.warning(self, "이미지 로드 오류", f"이미지를 읽을 수 없습니다:\n{exc}")

    def mark_clear_cover(self) -> None:
        if not self.get_selected_tracks():
            return
        self._pending_art_action = "clear"
        self._pending_art_bytes = None
        self.art_widget.clear_preview("앨범아트 삭제 예정\n('저장' 클릭 시 반영)", "삭제 대기 중")

    def export_selected_cover(self) -> None:
        selected = self.get_selected_tracks()
        target_track = next((t for t in selected if t.has_album_art and t.album_art_data), None)
        if not target_track:
            QMessageBox.information(self, "알림", "선택된 곡에 추출할 앨범아트가 없습니다.")
            return

        default_out = target_track.file_path.parent / "cover.jpg"
        save_path, _ = QFileDialog.getSaveFileName(
            self,
            "앨범아트 이미지 저장",
            str(default_out),
            "JPEG Image (*.jpg);;PNG Image (*.png)",
        )
        if save_path:
            try:
                out = export_album_art(target_track, Path(save_path))
                self.status_msg.setText(f"앨범아트 추출 완료: {out}")
            except Exception as exc:
                QMessageBox.critical(self, "추출 실패", str(exc))

    def build_current_editor_patch(self, multi_mode: bool) -> TagPatch:
        """Construct TagPatch from right-side editor state."""
        def val_or_none(key: str, current_text: str) -> Optional[str]:
            if not multi_mode or key in self._dirty_fields:
                return current_text.strip()
            return None

        return TagPatch(
            title=val_or_none("title", self.f_title.text()),
            artist=val_or_none("artist", self.f_artist.text()),
            album=val_or_none("album", self.f_album.text()),
            album_artist=val_or_none("album_artist", self.f_album_artist.text()),
            track_number=val_or_none("track_number", self.f_track.text()),
            disc_number=val_or_none("disc_number", self.f_disc.text()),
            year=val_or_none("year", self.f_year.text()),
            genre=val_or_none("genre", self.f_genre.currentText()),
            composer=val_or_none("composer", self.f_composer.text()),
            comment=val_or_none("comment", self.f_comment.text()),
            lyrics=val_or_none("lyrics", self.f_lyrics.toPlainText()),
            album_art_action=self._pending_art_action,
            album_art_data=self._pending_art_bytes,
            album_art_mime=self._pending_art_mime,
        )

    def save_editor_changes(self) -> None:
        selected = self.get_selected_tracks()
        if not selected:
            return

        multi = len(selected) > 1
        if multi and not self._dirty_fields and self._pending_art_action == "keep":
            self.status_msg.setText("변경된 항목이 없습니다.")
            return

        patch = self.build_current_editor_patch(multi_mode=multi)
        saved_keys: Set[str] = set()
        errors: List[str] = []

        for tr in selected:
            try:
                updated = apply_tag_patch(tr.file_path, patch)
                key = str(updated.file_path)
                self.tracks_by_path[key] = updated
                saved_keys.add(key)
            except Exception as exc:
                errors.append(f"{tr.file_path.name}: {exc}")

        self._refresh_all_views(preserve_selected_paths=saved_keys)
        if errors:
            QMessageBox.warning(
                self,
                "일부 파일 저장 실패",
                "다음 파일 저장 중 오류가 발생했습니다:\n" + "\n".join(errors[:10]),
            )
        else:
            self.status_msg.setText(f"✅ {len(saved_keys)}곡의 ID3 태그 및 앨범아트가 저장되었습니다.")

    # ------------------------------------------------------------------
    # Smart Tools: Track Auto-Numbering, Mojibake Repair, Filename->Tag, Online Search
    # ------------------------------------------------------------------
    def auto_number_selected_tracks(self) -> None:
        selected = self.get_selected_tracks()
        if not selected:
            return
        total = len(selected)
        saved_keys: Set[str] = set()
        for idx, tr in enumerate(selected, start=1):
            num_str = f"{idx:02d}/{total:02d}" if total > 1 else "01"
            updated = apply_tag_patch(tr.file_path, TagPatch(track_number=num_str))
            key = str(updated.file_path)
            self.tracks_by_path[key] = updated
            saved_keys.add(key)

        self._refresh_all_views(preserve_selected_paths=saved_keys)
        self.status_msg.setText(f"🔢 선택된 {total}곡에 트랙 번호(01~{total:02d})를 자동 부여했습니다.")

    def repair_mojibake_tracks(self) -> None:
        selected = self.get_selected_tracks()
        targets = selected if selected else list(self.tracks_by_path.values())
        if not targets:
            QMessageBox.information(self, "알림", "먼저 음악 폴더나 MP3 파일을 불러와 주세요.")
            return

        fixed_cnt = 0
        keep_keys = {str(t.file_path) for t in selected}
        for tr in targets:
            updated, changed = fix_track_mojibake(tr.file_path)
            if changed:
                self.tracks_by_path[str(updated.file_path)] = updated
                fixed_cnt += 1

        self._refresh_all_views(preserve_selected_paths=keep_keys)
        if fixed_cnt > 0:
            QMessageBox.information(
                self,
                "한글 태그 복구 완료",
                f"총 {fixed_cnt}곡의 깨진 한글(CP949/EUC-KR) 태그를 정상 유니코드(ID3v2.3 UTF-16)로 복구했습니다!",
            )
            self.status_msg.setText(f"🔧 {fixed_cnt}곡의 깨진 한글 태그 복구 완료.")
        else:
            QMessageBox.information(
                self,
                "깨진 한글 없음",
                "검사한 곡들 중 깨진 한글(CP949 인코딩 오류)로 의심되는 태그가 없습니다.",
            )

    def open_filename_to_tag_dialog(self) -> None:
        selected = self.get_selected_tracks()
        targets = selected if selected else self.get_visible_tracks()
        if not targets:
            QMessageBox.information(self, "알림", "먼저 MP3 파일을 불러와 주세요.")
            return

        dlg = FilenameToTagDialog(targets, parent=self)
        if dlg.exec() == FilenameToTagDialog.DialogCode.Accepted and dlg.computed_patches:
            keep_keys = {str(t.file_path) for t in selected}
            applied = 0
            for tr, patch in dlg.computed_patches:
                try:
                    updated = apply_tag_patch(tr.file_path, patch)
                    self.tracks_by_path[str(updated.file_path)] = updated
                    applied += 1
                except Exception:
                    continue
            self._refresh_all_views(preserve_selected_paths=keep_keys)
            self.status_msg.setText(f"✨ {applied}곡의 파일명에서 태그를 자동 추출해 저장했습니다.")

    def open_online_search_for_selected(self) -> None:
        selected = self.get_selected_tracks()
        if not selected:
            QMessageBox.information(self, "알림", "온라인 검색을 실행할 곡을 선택해 주세요.")
            return

        dlg = OnlineSearchDialog(selected[0], multi_count=len(selected), parent=self)
        if dlg.exec() != OnlineSearchDialog.DialogCode.Accepted or not dlg.selected_match:
            return

        match: OnlineMatch = dlg.selected_match
        mode = dlg.apply_mode
        cover = dlg.downloaded_cover

        keep_keys: Set[str] = set()
        for tr in selected:
            patch = TagPatch()
            if mode in ("both", "tags_only"):
                if len(selected) == 1:
                    patch.title = match.title or tr.title
                    patch.track_number = match.formatted_track or tr.track_number
                # When multiple tracks are selected, apply shared album-level metadata without clobbering individual titles!
                patch.artist = match.artist or tr.artist
                patch.album = match.album or tr.album
                patch.album_artist = match.album_artist or match.artist or tr.album_artist
                patch.disc_number = match.disc_number or tr.disc_number
                patch.year = match.year or tr.year
                patch.genre = match.genre or tr.genre

            if mode in ("both", "cover_only") and cover:
                patch.album_art_action = "set"
                patch.album_art_data = cover
                patch.album_art_mime = "image/jpeg"

            updated = apply_tag_patch(tr.file_path, patch)
            key = str(updated.file_path)
            self.tracks_by_path[key] = updated
            keep_keys.add(key)

        self._refresh_all_views(preserve_selected_paths=keep_keys)
        self.status_msg.setText(
            f"🌐 온라인 검색 결과('{match.album}')를 {len(keep_keys)}곡에 적용했습니다."
        )

    def auto_match_selected_tracks(self) -> None:
        if self._match_worker and self._match_worker.isRunning():
            return
        selected = self.get_selected_tracks()
        targets = selected if selected else self.get_visible_tracks()
        if not targets:
            QMessageBox.information(self, "알림", "온라인 자동 매칭할 곡을 먼저 불러오거나 선택해 주세요.")
            return

        ans = QMessageBox.question(
            self,
            "온라인 자동 매칭 확인",
            f"대상 {len(targets)}곡의 제목/아티스트를 분석해 iTunes에서 태그와 고화질 앨범아트(1000x1000)를 자동으로 채우시겠습니까?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        self.progress_bar.setVisible(True)
        self.progress_bar.setRange(0, len(targets))
        self.progress_bar.setValue(0)

        self._match_worker = _BatchAutoMatchWorker(targets)
        self._match_worker.progress.connect(self._on_auto_match_progress)
        self._match_worker.finished_updates.connect(self._on_auto_match_finished)
        self._match_worker.start()

    def _on_auto_match_progress(self, idx: int, total: int, filename: str) -> None:
        self.progress_bar.setValue(idx)
        self.status_msg.setText(f"🌐 온라인 태그/앨범아트 자동 매칭 중... ({idx}/{total}) — {filename}")

    def _on_auto_match_finished(self, updated_tracks: List[TrackInfo], matched_cnt: int) -> None:
        self.progress_bar.setVisible(False)
        keep_keys = {str(t.file_path) for t in self.get_selected_tracks()}
        for tr in updated_tracks:
            self.tracks_by_path[str(tr.file_path)] = tr
        self._refresh_all_views(preserve_selected_paths=keep_keys)
        QMessageBox.information(
            self,
            "온라인 자동 매칭 완료",
            f"총 {matched_cnt}곡의 태그 및 고화질 앨범아트가 자동으로 업데이트되었습니다.",
        )
        self.status_msg.setText(f"🌐 온라인 자동 매칭 완료: {matched_cnt}곡 업데이트됨.")

    # ------------------------------------------------------------------
    # Folder Classification / Album Organization & Undo History
    # ------------------------------------------------------------------
    def open_organize_dialog(self, only_selected: bool = False) -> None:
        if only_selected:
            targets = self.get_selected_tracks()
        else:
            targets = list(self.tracks_by_path.values())

        if not targets:
            QMessageBox.information(self, "알림", "정리할 MP3 파일을 먼저 불러와 주세요.")
            return

        default_dir = (
            self.source_roots[0]
            if self.source_roots
            else targets[0].file_path.parent
        )

        dlg = OrganizePreviewDialog(targets, default_output_dir=default_dir, parent=self)
        if dlg.exec() != OrganizePreviewDialog.DialogCode.Accepted or not dlg.final_rule:
            return

        batch, path_map, errors = execute_organize_plan(
            dlg.final_plan,
            dlg.final_rule,
            source_roots=self.source_roots,
            history_file=self.history_file,
        )

        # Update in-memory track paths if files were moved
        for old_path, new_path in path_map.items():
            old_key = str(old_path)
            tr = self.tracks_by_path.pop(old_key, None)
            if tr is not None:
                tr.file_path = new_path
                self.tracks_by_path[str(new_path)] = tr

        if dlg.final_rule.base_output_dir.resolve() not in self.source_roots:
            self.source_roots.append(dlg.final_rule.base_output_dir.resolve())

        self._refresh_all_views()

        mode_kr = "이동" if dlg.final_rule.mode == "move" else "복사"
        msg = (
            f"총 {len(batch.items)}곡의 자동 폴더 분류({mode_kr})가 완료되었습니다!\n"
            f"기준 폴더: {batch.base_output_dir}"
        )
        if batch.created_covers:
            msg += f"\n생성된 앨범 폴더 cover.jpg: {len(batch.created_covers)}개"
        if errors:
            msg += "\n\n오류 내역:\n" + "\n".join(errors[:8])
        msg += "\n\n💡 언제든 상단 '↩️ 실행 취소 / 히스토리' 버튼에서 원래 위치로 되돌릴 수 있습니다."
        QMessageBox.information(self, "자동 폴더 분류 완료", msg)
        self.status_msg.setText(f"📁 {len(batch.items)}곡 폴더 분류 완료 (실행 취소 가능).")

    def open_undo_history_dialog(self) -> None:
        dlg = UndoHistoryDialog(history_file=self.history_file, parent=self)
        dlg.exec()
        if dlg.restored_path_map:
            for curr_dst, orig_src in dlg.restored_path_map.items():
                tr = self.tracks_by_path.pop(str(curr_dst), None)
                if tr is not None:
                    tr.file_path = orig_src
                    self.tracks_by_path[str(orig_src)] = tr
            self._refresh_all_views()
            self.status_msg.setText(
                f"↩️ {len(dlg.restored_path_map)}곡이 원래 폴더와 파일명으로 복구되었습니다."
            )

    # ------------------------------------------------------------------
    # Table Right-Click Context Menu & File Manager Integration
    # ------------------------------------------------------------------
    def _show_table_context_menu(self, pos) -> None:
        selected = self.get_selected_tracks()
        if not selected:
            return

        menu = QMenu(self)

        act_online = QAction("🌐 온라인 태그 · 고화질 앨범아트 검색...", self)
        act_online.triggered.connect(self.open_online_search_for_selected)
        menu.addAction(act_online)

        act_auto_online = QAction(f"🤖 선택한 {len(selected)}곡 온라인 자동 매칭", self)
        act_auto_online.triggered.connect(self.auto_match_selected_tracks)
        menu.addAction(act_auto_online)

        menu.addSeparator()

        act_fn = QAction("✨ 파일명에서 태그 추출...", self)
        act_fn.triggered.connect(self.open_filename_to_tag_dialog)
        menu.addAction(act_fn)

        act_num = QAction(f"🔢 트랙 번호 자동 매기기 (01~{len(selected):02d})", self)
        act_num.triggered.connect(self.auto_number_selected_tracks)
        menu.addAction(act_num)

        act_kor = QAction("🔧 깨진 한글 태그 자동 복구", self)
        act_kor.triggered.connect(self.repair_mojibake_tracks)
        menu.addAction(act_kor)

        menu.addSeparator()

        act_org = QAction(f"📁 선택한 {len(selected)}곡만 폴더 자동 분류...", self)
        act_org.triggered.connect(lambda: self.open_organize_dialog(only_selected=True))
        menu.addAction(act_org)

        act_reveal = QAction("📂 탐색기 / Finder에서 파일 위치 열기", self)
        act_reveal.triggered.connect(lambda: self._reveal_in_file_manager(selected[0].file_path))
        menu.addAction(act_reveal)

        act_remove = QAction("🗑️ 현재 목록에서 제외 (원본 파일은 유지)", self)
        act_remove.triggered.connect(self._remove_selected_from_list)
        menu.addAction(act_remove)

        menu.exec(self.track_table.viewport().mapToGlobal(pos))

    def _remove_selected_from_list(self) -> None:
        for tr in self.get_selected_tracks():
            self.tracks_by_path.pop(str(tr.file_path), None)
        self._refresh_all_views(preserve_selected_paths=set())

    @staticmethod
    def _reveal_in_file_manager(file_path: Path) -> None:
        p = file_path.resolve()
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", str(p)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p.parent)])
        except Exception:
            pass
