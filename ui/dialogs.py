from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.models import (
    HistoryBatch,
    OnlineMatch,
    OrganizePlanItem,
    OrganizeRule,
    TagPatch,
    TrackInfo,
)
from core.online_search import (
    build_track_query,
    download_image_bytes,
    search_online_metadata,
)
from core.organizer import (
    DEFAULT_HISTORY_PATH,
    PRESET_PATTERNS,
    build_organize_plan,
    load_history,
    undo_history_batch,
)
from core.tag_manager import infer_tags_from_filename


class _SearchWorker(QThread):
    finished_results = Signal(list, str)

    def __init__(self, query: str, provider: str, ref_track: Optional[TrackInfo]) -> None:
        super().__init__()
        self.query = query
        self.provider = provider
        self.ref_track = ref_track

    def run(self) -> None:
        try:
            items = search_online_metadata(
                self.query,
                provider=self.provider,
                reference_track=self.ref_track,
                limit=20,
            )
            self.finished_results.emit(items, "")
        except Exception as exc:
            self.finished_results.emit([], str(exc))


class _CoverDownloadWorker(QThread):
    finished_cover = Signal(int, bytes)

    def __init__(self, row_index: int, highres_url: str, thumb_url: str) -> None:
        super().__init__()
        self.row_index = row_index
        self.highres_url = highres_url
        self.thumb_url = thumb_url

    def run(self) -> None:
        raw = download_image_bytes(self.highres_url, self.thumb_url)
        self.finished_cover.emit(self.row_index, raw or b"")


class OnlineSearchDialog(QDialog):
    """Interactive dialog for searching online track metadata and 1000x1000 high-res cover art."""

    def __init__(self, reference_track: Optional[TrackInfo], multi_count: int = 1, parent=None) -> None:
        super().__init__(parent)
        self.reference_track = reference_track
        self.multi_count = multi_count
        self.results: List[OnlineMatch] = []
        self.cover_cache: Dict[int, bytes] = {}

        self.selected_match: Optional[OnlineMatch] = None
        self.downloaded_cover: Optional[bytes] = None
        self.apply_mode: str = "both"  # "both" | "cover_only" | "tags_only"

        self._search_worker: Optional[_SearchWorker] = None
        self._cover_worker: Optional[_CoverDownloadWorker] = None

        self.setWindowTitle("온라인 음원 태그 & 고화질 앨범아트 검색")
        self.resize(940, 560)
        self._build_ui()

        initial_q = build_track_query(reference_track) if reference_track else ""
        if initial_q:
            self.query_edit.setText(initial_q)
            self.start_search()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        top_row = QHBoxLayout()
        self.provider_combo = QComboBox()
        self.provider_combo.addItem("iTunes (한국/글로벌 + 1000px 고화질 커버)", "itunes")
        self.provider_combo.addItem("MusicBrainz + CoverArtArchive", "musicbrainz")
        self.provider_combo.addItem("통합 검색 (iTunes + MusicBrainz)", "all")

        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText("아티스트명 + 곡명 또는 앨범명을 입력하세요...")
        self.query_edit.returnPressed.connect(self.start_search)

        self.search_btn = QPushButton("🔍 검색")
        self.search_btn.setObjectName("PrimaryBtn")
        self.search_btn.clicked.connect(self.start_search)

        top_row.addWidget(self.provider_combo, 1)
        top_row.addWidget(self.query_edit, 3)
        top_row.addWidget(self.search_btn)
        root.addLayout(top_row)

        self.status_label = QLabel("검색어를 입력하고 검색 버튼을 눌러주세요.")
        self.status_label.setObjectName("MutedLabel")
        root.addWidget(self.status_label)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["일치율", "제목", "아티스트", "앨범", "트랙", "연도", "출처"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTriggers.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._on_row_selected)
        splitter.addWidget(self.table)

        preview_card = QFrame()
        preview_card.setObjectName("CardPanel")
        preview_card.setFixedWidth(260)
        p_layout = QVBoxLayout(preview_card)
        p_layout.setContentsMargins(14, 14, 14, 14)
        p_layout.setSpacing(8)

        title_lbl = QLabel("고화질 앨범아트 미리보기")
        title_lbl.setObjectName("SectionTitle")
        title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.cover_label = QLabel("결과 항목을 선택하세요")
        self.cover_label.setFixedSize(224, 224)
        self.cover_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover_label.setWordWrap(True)
        self.cover_label.setStyleSheet(
            "background-color: #0f172a; border: 1px solid #334155; border-radius: 8px; color: #94a3b8;"
        )

        self.cover_meta_label = QLabel("")
        self.cover_meta_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover_meta_label.setObjectName("MutedLabel")

        self.detail_label = QLabel("")
        self.detail_label.setWordWrap(True)
        self.detail_label.setStyleSheet("font-size: 12px; color: #cbd5e1;")

        p_layout.addWidget(title_lbl)
        p_layout.addWidget(self.cover_label, alignment=Qt.AlignmentFlag.AlignCenter)
        p_layout.addWidget(self.cover_meta_label)
        p_layout.addWidget(self.detail_label)
        p_layout.addStretch(1)

        splitter.addWidget(preview_card)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)

        btn_row = QHBoxLayout()
        if self.multi_count > 1:
            hint = QLabel(f"💡 현재 {self.multi_count}곡이 선택되어 있습니다. 여러 곡에는 '앨범아트만 적용'을 권장합니다.")
            hint.setObjectName("MutedLabel")
            btn_row.addWidget(hint)
        btn_row.addStretch(1)

        self.apply_cover_btn = QPushButton("🖼️ 앨범아트만 적용")
        self.apply_cover_btn.setEnabled(False)
        self.apply_cover_btn.clicked.connect(lambda: self._accept_with_mode("cover_only"))

        self.apply_tags_btn = QPushButton("🏷️ 태그만 적용")
        self.apply_tags_btn.setEnabled(False)
        self.apply_tags_btn.clicked.connect(lambda: self._accept_with_mode("tags_only"))

        self.apply_both_btn = QPushButton("✨ 태그 + 고화질 앨범아트 적용")
        self.apply_both_btn.setObjectName("PrimaryBtn")
        self.apply_both_btn.setEnabled(False)
        self.apply_both_btn.clicked.connect(lambda: self._accept_with_mode("both"))

        cancel_btn = QPushButton("닫기")
        cancel_btn.clicked.connect(self.reject)

        btn_row.addWidget(self.apply_cover_btn)
        btn_row.addWidget(self.apply_tags_btn)
        btn_row.addWidget(self.apply_both_btn)
        btn_row.addWidget(cancel_btn)
        root.addLayout(btn_row)

    def start_search(self) -> None:
        query = self.query_edit.text().strip()
        if not query:
            return
        if self._search_worker and self._search_worker.isRunning():
            return

        self.search_btn.setEnabled(False)
        self.status_label.setText(f"'{query}' 온라인 음원 DB 검색 중...")
        self.table.setRowCount(0)
        self.results.clear()
        self.cover_cache.clear()
        self._update_action_buttons()

        provider = str(self.provider_combo.currentData())
        self._search_worker = _SearchWorker(query, provider, self.reference_track)
        self._search_worker.finished_results.connect(self._on_search_finished)
        self._search_worker.start()

    def _on_search_finished(self, items: list, err: str) -> None:
        self.search_btn.setEnabled(True)
        if err:
            self.status_label.setText(f"검색 오류: {err}")
            return
        self.results = items
        if not items:
            self.status_label.setText("일치하는 검색 결과가 없습니다. 검색어를 조금 더 짧게 입력해 보세요.")
            return

        self.status_label.setText(f"검색 결과 {len(items)}건 — 원하는 항목을 선택해 적용하세요.")
        self.table.setRowCount(len(items))
        for r, m in enumerate(items):
            pct = f"{int(round(m.score * 100))}%" if m.score > 0 else "-"
            vals = [pct, m.title, m.artist, m.album, m.formatted_track, m.year, m.source]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(val)
                if c in (0, 4, 5):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(r, c, item)

        self.table.selectRow(0)

    def _on_row_selected(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            self.selected_match = None
            self._update_action_buttons()
            return

        idx = rows[0].row()
        if idx < 0 or idx >= len(self.results):
            return
        match = self.results[idx]
        self.selected_match = match
        self.detail_label.setText(
            f"곡명: {match.title}\n아티스트: {match.artist}\n앨범: {match.album}\n장르: {match.genre or '-'}"
        )

        if idx in self.cover_cache:
            self._render_cover(self.cover_cache[idx])
        elif match.artwork_highres_url or match.artwork_thumb_url:
            self.downloaded_cover = None
            self.cover_label.setPixmap(QPixmap())
            self.cover_label.setText("고화질 커버 불러오는 중...")
            self.cover_meta_label.setText("")
            self._cover_worker = _CoverDownloadWorker(
                idx, match.artwork_highres_url, match.artwork_thumb_url
            )
            self._cover_worker.finished_cover.connect(self._on_cover_downloaded)
            self._cover_worker.start()
        else:
            self._render_cover(b"")

        self._update_action_buttons()

    def _on_cover_downloaded(self, row_idx: int, raw: bytes) -> None:
        self.cover_cache[row_idx] = raw
        rows = self.table.selectionModel().selectedRows()
        if rows and rows[0].row() == row_idx:
            self._render_cover(raw)
            self._update_action_buttons()

    def _render_cover(self, raw: bytes) -> None:
        if not raw:
            self.downloaded_cover = None
            self.cover_label.setPixmap(QPixmap())
            self.cover_label.setText("제공되는 앨범아트 없음")
            self.cover_meta_label.setText("-")
            return

        pix = QPixmap()
        if not pix.loadFromData(raw):
            self.downloaded_cover = None
            self.cover_label.setText("이미지 디코딩 실패")
            return

        self.downloaded_cover = raw
        self.cover_label.setText("")
        self.cover_label.setPixmap(
            pix.scaled(
                224,
                224,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        self.cover_meta_label.setText(f"{pix.width()} × {pix.height()} px")

    def _update_action_buttons(self) -> None:
        has_match = self.selected_match is not None
        has_cover = bool(self.downloaded_cover)
        self.apply_tags_btn.setEnabled(has_match)
        self.apply_cover_btn.setEnabled(has_match and has_cover)
        self.apply_both_btn.setEnabled(has_match)

    def _accept_with_mode(self, mode: str) -> None:
        # If user clicked "both" before async cover finished downloading, fetch synchronously
        if (
            mode in ("both", "cover_only")
            and self.selected_match
            and not self.downloaded_cover
            and (self.selected_match.artwork_highres_url or self.selected_match.artwork_thumb_url)
        ):
            self.downloaded_cover = download_image_bytes(
                self.selected_match.artwork_highres_url,
                self.selected_match.artwork_thumb_url,
            )
        self.apply_mode = mode
        self._wait_workers()
        self.accept()

    def _wait_workers(self) -> None:
        for w in (self._search_worker, self._cover_worker):
            if w is not None and w.isRunning():
                w.wait(1500)

    def reject(self) -> None:
        self._wait_workers()
        super().reject()


class FilenameToTagDialog(QDialog):
    """Preview and extract ID3 tags from filenames and folder names."""

    PATTERNS = [
        ("자동 스마트 분석 (트랙 / 아티스트 / 제목 / 부모폴더 연도·앨범)", "auto"),
        ("{track} - {artist} - {title}  (예: 01 - 아이유 - 밤편지)", "{track} - {artist} - {title}"),
        ("{artist} - {title}  (예: 아이유 - 밤편지)", "{artist} - {title}"),
        ("{track} - {title}  (예: 01 - 밤편지)", "{track} - {title}"),
        ("{track}. {title}  (예: 01. 밤편지)", "{track}. {title}"),
        ("{artist} - {album} - {track} - {title}", "{artist} - {album} - {track} - {title}"),
    ]

    def __init__(self, tracks: Sequence[TrackInfo], parent=None) -> None:
        super().__init__(parent)
        self.tracks = list(tracks)
        self.computed_patches: List[Tuple[TrackInfo, TagPatch]] = []

        self.setWindowTitle(f"파일명에서 태그 자동 추출 ({len(self.tracks)}곡)")
        self.resize(880, 520)
        self._build_ui()
        self._refresh_preview()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        form_card = QFrame()
        form_card.setObjectName("CardPanel")
        fl = QFormLayout(form_card)
        fl.setContentsMargins(14, 12, 14, 12)
        fl.setSpacing(8)

        self.preset_combo = QComboBox()
        for label, pat in self.PATTERNS:
            self.preset_combo.addItem(label, pat)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)

        self.pattern_edit = QLineEdit("auto")
        self.pattern_edit.setPlaceholderText("auto 또는 {track} - {artist} - {title}")
        self.pattern_edit.textChanged.connect(self._refresh_preview)

        self.only_empty_chk = QCheckBox("비어 있는 태그 항목만 채우기 (이미 입력된 기존 태그 보호)")
        self.only_empty_chk.setChecked(True)
        self.only_empty_chk.toggled.connect(self._refresh_preview)

        fl.addRow("추출 프리셋:", self.preset_combo)
        fl.addRow("적용 패턴:", self.pattern_edit)
        fl.addRow("", self.only_empty_chk)
        root.addWidget(form_card)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["원본 파일명", "추출 제목", "추출 아티스트", "추출 앨범", "추출 트랙", "추출 연도"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTriggers.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("MutedLabel")
        btn_row.addWidget(self.summary_label)
        btn_row.addStretch(1)

        apply_btn = QPushButton("✨ 태그 추출 적용")
        apply_btn.setObjectName("PrimaryBtn")
        apply_btn.clicked.connect(self.accept)

        cancel_btn = QPushButton("취소")
        cancel_btn.clicked.connect(self.reject)

        btn_row.addWidget(apply_btn)
        btn_row.addWidget(cancel_btn)
        root.addLayout(btn_row)

    def _on_preset_changed(self) -> None:
        pat = str(self.preset_combo.currentData())
        self.pattern_edit.setText(pat)

    def _refresh_preview(self) -> None:
        pat = self.pattern_edit.text().strip() or "auto"
        only_empty = self.only_empty_chk.isChecked()

        self.computed_patches.clear()
        self.table.setRowCount(len(self.tracks))
        updatable_count = 0

        for r, tr in enumerate(self.tracks):
            patch = infer_tags_from_filename(
                tr.file_path,
                pattern=pat,
                only_fill_empty=only_empty,
                existing=tr,
            )
            has_any = any(
                val is not None
                for val in (
                    patch.title,
                    patch.artist,
                    patch.album,
                    patch.track_number,
                    patch.year,
                )
            )
            if has_any:
                updatable_count += 1
                self.computed_patches.append((tr, patch))

            cols = [
                tr.file_path.name,
                patch.title if patch.title is not None else f"(유지: {tr.title or '-'})",
                patch.artist if patch.artist is not None else f"(유지: {tr.artist or '-'})",
                patch.album if patch.album is not None else f"(유지: {tr.album or '-'})",
                patch.track_number if patch.track_number is not None else f"(유지: {tr.track_number or '-'})",
                patch.year if patch.year is not None else f"(유지: {tr.year or '-'})",
            ]
            for c, text in enumerate(cols):
                item = QTableWidgetItem(text)
                if not text.startswith("(유지:") and c > 0:
                    item.setForeground(QColor("#34d399"))
                self.table.setItem(r, c, item)

        self.summary_label.setText(
            f"총 {len(self.tracks)}곡 중 {updatable_count}곡에서 새로운 태그가 채워집니다."
        )


class OrganizePreviewDialog(QDialog):
    """Dry-run preview and rule configuration dialog for automatic folder & album organization."""

    def __init__(
        self,
        tracks: Sequence[TrackInfo],
        default_output_dir: Path,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.tracks = list(tracks)
        self.default_output_dir = default_output_dir
        self.current_plan: List[OrganizePlanItem] = []
        self.final_rule: Optional[OrganizeRule] = None
        self.final_plan: List[OrganizePlanItem] = []

        self.setWindowTitle(f"자동 폴더 분류 & 앨범별 정리 미리보기 ({len(self.tracks)}곡)")
        self.resize(1060, 680)
        self._build_ui()
        self.refresh_plan()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        cfg_card = QFrame()
        cfg_card.setObjectName("CardPanel")
        cfg_layout = QVBoxLayout(cfg_card)
        cfg_layout.setContentsMargins(14, 12, 14, 12)
        cfg_layout.setSpacing(9)

        # Output base directory row
        dir_row = QHBoxLayout()
        dir_row.addWidget(QLabel("정리 기준 폴더:"))
        self.out_dir_edit = QLineEdit(str(self.default_output_dir))
        self.out_dir_edit.textChanged.connect(self.refresh_plan)
        browse_btn = QPushButton("📂 폴더 변경...")
        browse_btn.clicked.connect(self._browse_output_dir)
        dir_row.addWidget(self.out_dir_edit, 1)
        dir_row.addWidget(browse_btn)
        cfg_layout.addLayout(dir_row)

        # Preset & Custom template row
        pat_row = QHBoxLayout()
        pat_row.addWidget(QLabel("분류 규칙 프리셋:"))
        self.preset_combo = QComboBox()
        for label, pat in PRESET_PATTERNS:
            self.preset_combo.addItem(label, pat)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_selected)

        pat_row.addWidget(self.preset_combo, 2)
        pat_row.addWidget(QLabel("상세 패턴:"))
        self.pattern_edit = QLineEdit(PRESET_PATTERNS[0][1])
        self.pattern_edit.textChanged.connect(self.refresh_plan)
        pat_row.addWidget(self.pattern_edit, 2)
        cfg_layout.addLayout(pat_row)

        token_hint = QLabel(
            "사용 가능 변수: {album_artist} 앨범아티스트 · {artist} 아티스트 · {album} 앨범 · {track} 트랙번호(01) · {title} 제목 · {year} 연도 · {genre} 장르 · {disc} 디스크"
        )
        token_hint.setObjectName("MutedLabel")
        cfg_layout.addWidget(token_hint)

        # Options row
        opt_row = QHBoxLayout()
        opt_row.addWidget(QLabel("작업 방식:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("파일 이동 (Move — 기존 폴더에서 새 폴더로 정리)", "move")
        self.mode_combo.addItem("파일 복사 (Copy — 원본 파일 유지하고 새 폴더에 생성)", "copy")
        self.mode_combo.currentIndexChanged.connect(self.refresh_plan)

        opt_row.addWidget(self.mode_combo)
        opt_row.addSpacing(12)
        opt_row.addWidget(QLabel("중복 파일 처리:"))
        self.conflict_combo = QComboBox()
        self.conflict_combo.addItem("자동 번호 추가 (권장: 파일명 (2).mp3)", "rename")
        self.conflict_combo.addItem("건너뛰기 (기존 파일 보호)", "skip")
        self.conflict_combo.addItem("덮어쓰기", "overwrite")
        self.conflict_combo.currentIndexChanged.connect(self.refresh_plan)
        opt_row.addWidget(self.conflict_combo)

        opt_row.addSpacing(14)
        self.cover_chk = QCheckBox("앨범 폴더마다 cover.jpg 자동 저장")
        self.cover_chk.setChecked(True)
        self.cover_chk.toggled.connect(self.refresh_plan)

        self.clean_empty_chk = QCheckBox("이동 후 빈 원본 폴더 삭제")
        self.clean_empty_chk.setChecked(True)

        opt_row.addWidget(self.cover_chk)
        opt_row.addWidget(self.clean_empty_chk)
        opt_row.addStretch(1)
        cfg_layout.addLayout(opt_row)

        root.addWidget(cfg_card)

        # Tabs: 1) Table plan with checkboxes, 2) Expected Folder Tree
        self.tabs = QTabWidget()

        # Tab 1: Plan table
        tab1 = QWidget()
        t1_layout = QVBoxLayout(tab1)
        t1_layout.setContentsMargins(8, 8, 8, 8)
        self.plan_table = QTableWidget(0, 5)
        self.plan_table.setHorizontalHeaderLabels(
            ["실행", "상태", "곡 제목", "현재 경로", "정리 후 새 경로 (기준 폴더 내)"]
        )
        self.plan_table.setAlternatingRowColors(True)
        self.plan_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.plan_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.plan_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.plan_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.plan_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.plan_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.plan_table.itemChanged.connect(self._on_table_checkbox_changed)
        t1_layout.addWidget(self.plan_table)
        self.tabs.addTab(tab1, "📋 파일별 이동/변경 미리보기")

        # Tab 2: Folder tree preview
        tab2 = QWidget()
        t2_layout = QVBoxLayout(tab2)
        t2_layout.setContentsMargins(8, 8, 8, 8)
        self.folder_tree = QTreeWidget()
        self.folder_tree.setHeaderLabels(["예상 폴더 및 앨범 구조", "항목 정보"])
        self.folder_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        t2_layout.addWidget(self.folder_tree)
        self.tabs.addTab(tab2, "🌳 예상 앨범 폴더 트리 구조")

        root.addWidget(self.tabs, 1)

        # Bottom summary & buttons
        bottom_row = QHBoxLayout()
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("BadgeInfo")
        bottom_row.addWidget(self.summary_label)
        bottom_row.addStretch(1)

        self.exec_btn = QPushButton("🚀 미리보기대로 폴더 정리 실행")
        self.exec_btn.setObjectName("AccentGreenBtn")
        self.exec_btn.clicked.connect(self._on_confirm_execute)

        cancel_btn = QPushButton("취소")
        cancel_btn.clicked.connect(self.reject)

        bottom_row.addWidget(self.exec_btn)
        bottom_row.addWidget(cancel_btn)
        root.addLayout(bottom_row)

    def _browse_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "정리된 폴더들이 생성될 기준 폴더 선택",
            self.out_dir_edit.text().strip() or str(Path.home()),
        )
        if chosen:
            self.out_dir_edit.setText(chosen)

    def _on_preset_selected(self) -> None:
        pat = str(self.preset_combo.currentData())
        self.pattern_edit.setText(pat)

    def _build_rule(self) -> OrganizeRule:
        base_str = self.out_dir_edit.text().strip() or str(self.default_output_dir)
        return OrganizeRule(
            base_output_dir=Path(base_str),
            pattern=self.pattern_edit.text().strip() or PRESET_PATTERNS[0][1],
            mode=str(self.mode_combo.currentData()),
            conflict_policy=str(self.conflict_combo.currentData()),
            pad_track_digits=2,
            save_folder_cover=self.cover_chk.isChecked(),
            remove_empty_source_dirs=self.clean_empty_chk.isChecked(),
        )

    def refresh_plan(self) -> None:
        rule = self._build_rule()
        self.current_plan = build_organize_plan(self.tracks, rule)

        self.plan_table.blockSignals(True)
        self.plan_table.setRowCount(len(self.current_plan))

        base_resolved = Path(rule.base_output_dir).expanduser().resolve()
        for r, item in enumerate(self.current_plan):
            chk_item = QTableWidgetItem()
            chk_item.setFlags(
                Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
            )
            if item.status == "same_path":
                chk_item.setCheckState(Qt.CheckState.Unchecked)
                chk_item.setFlags(Qt.ItemFlag.ItemIsSelectable)
            else:
                chk_item.setCheckState(
                    Qt.CheckState.Checked if item.enabled else Qt.CheckState.Unchecked
                )
            self.plan_table.setItem(r, 0, chk_item)

            status_item = QTableWidgetItem(item.note)
            if item.status == "ready":
                status_item.setForeground(QColor("#34d399"))
            elif item.status == "conflict_renamed":
                status_item.setForeground(QColor("#fbbf24"))
            elif item.status in ("same_path", "conflict_skip"):
                status_item.setForeground(QColor("#94a3b8"))
            else:
                status_item.setForeground(QColor("#f87171"))
            self.plan_table.setItem(r, 1, status_item)

            self.plan_table.setItem(r, 2, QTableWidgetItem(item.track_title))
            self.plan_table.setItem(r, 3, QTableWidgetItem(str(item.source_path)))

            try:
                rel_dst = str(item.target_path.relative_to(base_resolved))
            except ValueError:
                rel_dst = str(item.target_path)
            dst_item = QTableWidgetItem(rel_dst)
            dst_item.setForeground(QColor("#93c5fd"))
            self.plan_table.setItem(r, 4, dst_item)

        self.plan_table.blockSignals(False)
        self._rebuild_tree_and_summary(rule)

    def _on_table_checkbox_changed(self, changed_item: QTableWidgetItem) -> None:
        if changed_item.column() != 0:
            return
        row = changed_item.row()
        if 0 <= row < len(self.current_plan):
            self.current_plan[row].enabled = (
                changed_item.checkState() == Qt.CheckState.Checked
            )
            self._rebuild_tree_and_summary(self._build_rule())

    def _rebuild_tree_and_summary(self, rule: OrganizeRule) -> None:
        self.folder_tree.clear()
        base_resolved = Path(rule.base_output_dir).expanduser().resolve()
        root_node = QTreeWidgetItem([f"📁 {base_resolved}", "기준 출력 폴더"])
        self.folder_tree.addTopLevelItem(root_node)

        dir_nodes: Dict[Tuple[str, ...], QTreeWidgetItem] = {(): root_node}
        cover_dirs_added = set()
        album_folders = set()
        active_count = 0
        same_count = 0

        for item in self.current_plan:
            if item.status == "same_path":
                same_count += 1
            if not item.enabled or item.source_path == item.target_path:
                continue

            active_count += 1
            try:
                rel = item.target_path.relative_to(base_resolved)
                parts = rel.parts
            except ValueError:
                parts = item.target_path.parts

            folder_parts = parts[:-1]
            album_folders.add(folder_parts)

            cur_prefix: Tuple[str, ...] = ()
            for seg in folder_parts:
                next_prefix = (*cur_prefix, seg)
                if next_prefix not in dir_nodes:
                    folder_node = QTreeWidgetItem([f"📁 {seg}", "폴더"])
                    dir_nodes[cur_prefix].addChild(folder_node)
                    dir_nodes[next_prefix] = folder_node
                cur_prefix = next_prefix

            parent_node = dir_nodes[cur_prefix]
            file_node = QTreeWidgetItem([f"🎵 {parts[-1]}", f"원본: {item.source_path.name}"])
            file_node.setForeground(0, QColor("#e2e8f0"))
            parent_node.addChild(file_node)

            if rule.save_folder_cover and item.cover_bytes and cur_prefix not in cover_dirs_added:
                cover_dirs_added.add(cur_prefix)
                cov_node = QTreeWidgetItem(["🖼️ cover.jpg", "자동 추출 앨범 커버"])
                cov_node.setForeground(0, QColor("#fbbf24"))
                parent_node.addChild(cov_node)

        self.folder_tree.expandAll()
        mode_kr = "이동" if rule.mode == "move" else "복사"
        self.summary_label.setText(
            f"실행 예정: {active_count}곡 ({mode_kr}) · 생성될 폴더: {len(album_folders)}개 · 이미 정위치: {same_count}곡"
        )
        self.exec_btn.setEnabled(active_count > 0)

    def _on_confirm_execute(self) -> None:
        self.final_rule = self._build_rule()
        self.final_plan = list(self.current_plan)
        self.accept()


class UndoHistoryDialog(QDialog):
    """View past folder organization batches and revert them with 1-click Undo."""

    def __init__(self, history_file: Path = DEFAULT_HISTORY_PATH, parent=None) -> None:
        super().__init__(parent)
        self.history_file = history_file
        self.batches: List[HistoryBatch] = []
        self.restored_path_map: Dict[Path, Path] = {}

        self.setWindowTitle("폴더 정리 작업 히스토리 & 실행 취소 (원상복구)")
        self.resize(920, 560)
        self._build_ui()
        self.reload_batches()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        info_lbl = QLabel(
            "💡 파일 이동/복사 작업은 자동 기록됩니다. 잘못 분류했더라도 선택한 작업을 클릭해 원래 폴더와 파일명으로 안전하게 되돌릴 수 있습니다."
        )
        info_lbl.setWordWrap(True)
        info_lbl.setObjectName("MutedLabel")
        root.addWidget(info_lbl)

        self.batch_table = QTableWidget(0, 5)
        self.batch_table.setHorizontalHeaderLabels(
            ["작업 일시", "방식", "적용 패턴", "처리 곡 수", "상태"]
        )
        self.batch_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.batch_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.batch_table.setEditTriggers(QAbstractItemView.EditTriggers.NoEditTriggers)
        self.batch_table.setAlternatingRowColors(True)
        self.batch_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.batch_table.itemSelectionChanged.connect(self._on_batch_selected)
        root.addWidget(self.batch_table, 1)

        detail_lbl = QLabel("선택한 작업의 파일 이동 내역 (현재 위치 → 복구될 원래 위치):")
        detail_lbl.setObjectName("SectionTitle")
        root.addWidget(detail_lbl)

        self.item_table = QTableWidget(0, 2)
        self.item_table.setHorizontalHeaderLabels(["현재 파일 위치", "원래 파일 위치"])
        self.item_table.setEditTriggers(QAbstractItemView.EditTriggers.NoEditTriggers)
        self.item_table.setAlternatingRowColors(True)
        self.item_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.item_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.item_table, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.undo_btn = QPushButton("↩️ 선택한 작업 실행 취소 (원상복구)")
        self.undo_btn.setObjectName("WarnBtn")
        self.undo_btn.setEnabled(False)
        self.undo_btn.clicked.connect(self._perform_undo)

        close_btn = QPushButton("닫기")
        close_btn.clicked.connect(self.accept)

        btn_row.addWidget(self.undo_btn)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

    def reload_batches(self) -> None:
        # Show most recent batches first
        self.batches = list(reversed(load_history(self.history_file)))
        self.batch_table.setRowCount(len(self.batches))

        for r, b in enumerate(self.batches):
            mode_str = "파일 이동" if b.mode == "move" else "파일 복사"
            status_str = f"복구 완료 ({b.undone_at})" if b.undone else "원상복구 가능"
            cols = [b.timestamp, mode_str, b.pattern, f"{len(b.items)}곡", status_str]
            for c, val in enumerate(cols):
                it = QTableWidgetItem(val)
                if c == 4:
                    it.setForeground(QColor("#94a3b8") if b.undone else QColor("#34d399"))
                self.batch_table.setItem(r, c, it)

        self.item_table.setRowCount(0)
        if self.batches:
            self.batch_table.selectRow(0)
        else:
            self.undo_btn.setEnabled(False)

    def _on_batch_selected(self) -> None:
        rows = self.batch_table.selectionModel().selectedRows()
        if not rows:
            self.undo_btn.setEnabled(False)
            self.item_table.setRowCount(0)
            return

        idx = rows[0].row()
        if idx < 0 or idx >= len(self.batches):
            return
        batch = self.batches[idx]
        self.undo_btn.setEnabled(not batch.undone)

        self.item_table.setRowCount(len(batch.items))
        for r, rec in enumerate(batch.items):
            self.item_table.setItem(r, 0, QTableWidgetItem(rec.get("dst", "")))
            self.item_table.setItem(r, 1, QTableWidgetItem(rec.get("src", "")))

    def _perform_undo(self) -> None:
        rows = self.batch_table.selectionModel().selectedRows()
        if not rows:
            return
        batch = self.batches[rows[0].row()]
        if batch.undone:
            return

        ans = QMessageBox.question(
            self,
            "실행 취소 확인",
            f"[{batch.timestamp}] 정리 작업({len(batch.items)}곡)을 원래 폴더와 파일명으로 되돌리시겠습니까?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        try:
            restored_cnt, errors, rmap = undo_history_batch(batch.batch_id, self.history_file)
            self.restored_path_map.update(rmap)
            msg = f"총 {restored_cnt}개 파일이 원래 위치로 복구되었습니다."
            if errors:
                msg += "\n\n일부 알림:\n" + "\n".join(errors[:8])
            QMessageBox.information(self, "원상복구 완료", msg)
            self.reload_batches()
        except Exception as exc:
            QMessageBox.critical(self, "실행 취소 오류", str(exc))
