from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QMouseEvent, QPixmap
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout

SUPPORTED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


class AlbumArtDropWidget(QFrame):
    """
    Interactive album cover preview box supporting click-to-browse and image file Drag & Drop.
    """

    image_file_dropped = Signal(Path)
    clicked = Signal()

    def __init__(self, size: int = 196, parent=None) -> None:
        super().__init__(parent)
        self.box_size = size
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(size + 16, size + 38)
        self.setStyleSheet(
            """
            AlbumArtDropWidget {
                background-color: #0f172a;
                border: 2px dashed #334155;
                border-radius: 10px;
            }
            AlbumArtDropWidget:hover {
                border-color: #6366f1;
            }
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(7, 7, 7, 5)
        layout.setSpacing(4)

        self.image_label = QLabel()
        self.image_label.setFixedSize(size, size)
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setWordWrap(True)
        self.image_label.setStyleSheet(
            "background-color: #131c31; border-radius: 7px; color: #94a3b8; font-size: 12px;"
        )

        self.meta_label = QLabel("앨범아트 없음")
        self.meta_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.meta_label.setStyleSheet("color: #94a3b8; font-size: 11px; border: none;")

        layout.addWidget(self.image_label, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.meta_label)

        self.clear_preview()

    def clear_preview(self, placeholder_text: str = "앨범아트 없음\n\n클릭하거나 이미지를\n여기에 드래그하세요", meta_text: str = "미설정") -> None:
        self.image_label.setPixmap(QPixmap())
        self.image_label.setText(placeholder_text)
        self.meta_label.setText(meta_text)

    def set_cover_bytes(
        self,
        raw_bytes: Optional[bytes],
        mime: str = "",
        dimensions: tuple[int, int] = (0, 0),
        extra_note: str = "",
    ) -> None:
        if not raw_bytes:
            self.clear_preview()
            return

        pix = QPixmap()
        if not pix.loadFromData(raw_bytes):
            self.clear_preview("이미지 표시 불가", "손상된 이미지")
            return

        w = dimensions[0] or pix.width()
        h = dimensions[1] or pix.height()
        scaled = pix.scaled(
            self.box_size,
            self.box_size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.image_label.setText("")
        self.image_label.setPixmap(scaled)

        fmt = mime.replace("image/", "").upper() if mime else "IMG"
        info = f"{w}×{h} · {fmt}" if (w and h) else fmt
        if extra_note:
            info = f"{info} ({extra_note})"
        self.meta_label.setText(info)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    p = Path(url.toLocalFile())
                    if p.suffix.lower() in SUPPORTED_IMAGE_EXTS:
                        event.acceptProposedAction()
                        return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            if url.isLocalFile():
                p = Path(url.toLocalFile())
                if p.suffix.lower() in SUPPORTED_IMAGE_EXTS and p.is_file():
                    self.image_file_dropped.emit(p)
                    event.acceptProposedAction()
                    return
        event.ignore()
