from __future__ import annotations

import sys
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication


def configure_app_font(app: QApplication) -> None:
    """Select clean native Korean UI font on Windows, macOS, and Linux."""
    if sys.platform == "darwin":
        family = "Apple SD Gothic Neo"
        size = 13
    elif sys.platform == "win32":
        family = "Malgun Gothic"
        size = 10
    else:
        family = "Noto Sans CJK KR"
        size = 10

    font = QFont(family, size)
    font.setStyleHint(QFont.StyleHint.SansSerif)
    app.setFont(font)


DARK_STUDIO_QSS = """
QMainWindow, QDialog {
    background-color: #0f172a;
    color: #f1f5f9;
}

QWidget {
    color: #f1f5f9;
}

QLabel {
    color: #e2e8f0;
    background: transparent;
}

QLabel#SectionTitle {
    font-size: 14px;
    font-weight: 700;
    color: #f8fafc;
}

QLabel#MutedLabel {
    color: #94a3b8;
    font-size: 12px;
}

QLabel#BadgeInfo {
    background-color: #1e293b;
    color: #93c5fd;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 4px 10px;
    font-weight: 600;
}

QLabel#BadgeBatch {
    background-color: #312e81;
    color: #c7d2fe;
    border: 1px solid #4f46e5;
    border-radius: 6px;
    padding: 5px 10px;
    font-weight: 700;
}

QFrame#CardPanel {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 10px;
}

QFrame#TopToolbar {
    background-color: #1e293b;
    border-bottom: 1px solid #334155;
}

QPushButton {
    background-color: #334155;
    color: #f8fafc;
    border: 1px solid #475569;
    border-radius: 7px;
    padding: 6px 13px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #475569;
    border-color: #64748b;
}

QPushButton:pressed {
    background-color: #1e293b;
}

QPushButton:disabled {
    background-color: #1e293b;
    color: #64748b;
    border-color: #334155;
}

QPushButton#PrimaryBtn {
    background-color: #4f46e5;
    color: #ffffff;
    border: 1px solid #6366f1;
}

QPushButton#PrimaryBtn:hover {
    background-color: #6366f1;
}

QPushButton#AccentGreenBtn {
    background-color: #059669;
    color: #ffffff;
    border: 1px solid #10b981;
}

QPushButton#AccentGreenBtn:hover {
    background-color: #10b981;
}

QPushButton#WarnBtn {
    background-color: #b45309;
    color: #ffffff;
    border: 1px solid #d97706;
}

QPushButton#WarnBtn:hover {
    background-color: #d97706;
}

QPushButton#DangerBtn {
    background-color: #991b1b;
    color: #fecaca;
    border: 1px solid #dc2626;
}

QPushButton#DangerBtn:hover {
    background-color: #dc2626;
    color: #ffffff;
}

QLineEdit, QComboBox, QPlainTextEdit, QTextEdit, QSpinBox {
    background-color: #0f172a;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 9px;
    selection-background-color: #4f46e5;
}

QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {
    border: 1px solid #6366f1;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
}

QComboBox QAbstractItemView {
    background-color: #1e293b;
    color: #f8fafc;
    border: 1px solid #475569;
    selection-background-color: #4f46e5;
}

QTreeWidget, QTableWidget {
    background-color: #0f172a;
    alternate-background-color: #131c31;
    color: #e2e8f0;
    border: 1px solid #334155;
    border-radius: 8px;
    gridline-color: #1e293b;
    outline: none;
}

QTreeWidget::item, QTableWidget::item {
    padding: 4px 6px;
}

QTreeWidget::item:selected, QTableWidget::item:selected {
    background-color: #3730a3;
    color: #ffffff;
}

QHeaderView::section, QTableCornerButton::section {
    background-color: #1e293b;
    color: #cbd5e1;
    font-weight: 700;
    padding: 6px 8px;
    border: none;
    border-right: 1px solid #334155;
    border-bottom: 1px solid #334155;
}

QScrollArea {
    background: transparent;
    border: none;
}

QTabWidget::pane {
    border: 1px solid #334155;
    border-radius: 8px;
    background-color: #0f172a;
}

QTabBar::tab {
    background-color: #1e293b;
    color: #94a3b8;
    padding: 7px 16px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 4px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #4f46e5;
    color: #ffffff;
}

QProgressBar {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
    text-align: center;
    color: #f8fafc;
    height: 18px;
}

QProgressBar::chunk {
    background-color: #6366f1;
    border-radius: 5px;
}

QSplitter::handle {
    background-color: #1e293b;
    width: 4px;
}

QScrollBar:vertical {
    background: #0f172a;
    width: 10px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #334155;
    min-height: 24px;
    border-radius: 5px;
}

QScrollBar::handle:vertical:hover {
    background: #475569;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QScrollBar:horizontal {
    background: #0f172a;
    height: 10px;
    margin: 0px;
}

QScrollBar::handle:horizontal {
    background: #334155;
    min-width: 24px;
    border-radius: 5px;
}

QScrollBar::handle:horizontal:hover {
    background: #475569;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}

QCheckBox {
    spacing: 7px;
    color: #e2e8f0;
}

QMenu {
    background-color: #1e293b;
    color: #f1f5f9;
    border: 1px solid #475569;
    padding: 4px;
}

QMenu::item {
    padding: 6px 20px;
    border-radius: 4px;
}

QMenu::item:selected {
    background-color: #4f46e5;
    color: #ffffff;
}
"""
