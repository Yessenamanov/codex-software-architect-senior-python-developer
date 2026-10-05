"""Deterministic light workspace theme with a dark navigation shell."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QTranslator
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication


def apply_application_theme(application: QApplication, font_path: Path) -> None:
    """Apply the product theme and Russian text for Qt's standard dialogs."""
    translator_name = "cookieFreshRussianQtTranslator"
    if application.findChild(QTranslator, translator_name) is None:
        translator = QTranslator(application)
        translator.setObjectName(translator_name)
        translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if not translator.load("qtbase_ru", translations):
            raise RuntimeError("Не удалось загрузить русский перевод диалогов приложения.")
        application.installTranslator(translator)
    font_id = QFontDatabase.addApplicationFont(str(font_path))
    families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
    family = families[0] if families else "Segoe UI"
    application.setStyle("Fusion")
    application.setFont(QFont(family, 10))
    application.setStyleSheet(APP_STYLESHEET.replace("__APP_FONT__", family))


APP_STYLESHEET = """
QWidget {
    color: #17233b;
    font-family: "__APP_FONT__";
    font-size: 10pt;
}

QMainWindow, QWidget#appShell, QDialog, QMessageBox {
    background: #f3f6fa;
}

QFrame#sidebar {
    background: #0b2346;
    border: none;
}

QLabel#brandName {
    color: #ffffff;
    font-size: 11pt;
    font-weight: 700;
}

QLabel#brandCaption, QLabel#sidebarFooter {
    color: #9db0cc;
    font-size: 9pt;
}

QListWidget#navigation {
    background: transparent;
    border: none;
    outline: none;
    color: #dbe7f7;
    padding: 2px 8px;
}

QListWidget#navigation::item {
    border: none;
    border-radius: 7px;
    margin: 2px 0;
    padding: 10px 13px;
}

QListWidget#navigation::item:hover {
    background: #153763;
}

QListWidget#navigation::item:selected {
    background: #185bb0;
    color: #ffffff;
    font-weight: 600;
}

QFrame#contentArea {
    background: #f3f6fa;
    border: none;
}

QScrollArea#collectorScroll, QWidget#collectorContent, QScrollArea#settingsScroll,
QWidget#settingsContent, QScrollArea#collectorScroll > QWidget > QWidget,
QScrollArea#settingsScroll > QWidget > QWidget {
    background: #f3f6fa;
}

QLabel#pageTitle {
    color: #10213e;
    font-size: 22pt;
    font-weight: 700;
}

QLabel#pageSubtitle {
    color: #63738e;
    font-size: 10pt;
}

QTabWidget#contentTabs::pane {
    border: none;
    background: transparent;
}

QTabWidget#contentTabs > QWidget {
    background: transparent;
}

QFrame#statCard, QFrame#infoBanner {
    background: #ffffff;
    border: 1px solid #dfe6ef;
    border-radius: 9px;
}

QLabel#listingDecisionCard {
    background: #ffffff;
    border: 1px solid #dfe6ef;
    border-left: 4px solid #8a97a8;
    border-radius: 8px;
    padding: 12px;
    font-weight: 500;
}

QLabel#listingDecisionCard[decisionBand="hot"] { border-left-color: #16855b; }
QLabel#listingDecisionCard[decisionBand="potential"] { border-left-color: #2477c7; }
QLabel#listingDecisionCard[decisionBand="ordinary"] { border-left-color: #78869a; }
QLabel#listingDecisionCard[decisionBand="bad"] { border-left-color: #bd5260; }

QLabel#statTitle {
    color: #66758d;
    font-size: 9pt;
}

QLabel#statValue {
    color: #112442;
    font-size: 21pt;
    font-weight: 700;
}

QLabel#statValuePositive {
    color: #09834f;
    font-size: 21pt;
    font-weight: 700;
}

QLabel#statHint, QLabel#mutedText {
    color: #77859a;
    font-size: 9pt;
}

QLabel#infoTitle {
    color: #174b8e;
    font-size: 11pt;
    font-weight: 700;
}

QPushButton {
    min-height: 32px;
    padding: 0 14px;
    color: #174b8e;
    background: #ffffff;
    border: 1px solid #b8c8dc;
    border-radius: 6px;
    font-weight: 600;
}

QPushButton:hover {
    background: #edf5ff;
    border-color: #4f8ed8;
}

QPushButton:pressed {
    background: #dfeeff;
}

QPushButton:disabled {
    color: #9aa6b6;
    background: #edf0f4;
    border-color: #d7dde5;
}

QPushButton[primary="true"], QDialogButtonBox QPushButton {
    color: #ffffff;
    background: #1769c2;
    border-color: #1769c2;
}

QPushButton[primary="true"]:hover, QDialogButtonBox QPushButton:hover {
    background: #0f5aaa;
    border-color: #0f5aaa;
}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox,
QDateEdit, QDateTimeEdit {
    min-height: 32px;
    padding: 0 9px;
    color: #17233b;
    background: #ffffff;
    border: 1px solid #c8d3e0;
    border-radius: 6px;
    selection-background-color: #297bd0;
}

QTextEdit, QPlainTextEdit {
    padding: 7px 9px;
}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus, QDateTimeEdit:focus {
    border: 1px solid #2f7dcc;
}

QComboBox::drop-down {
    width: 28px;
    border: none;
}

QComboBox QAbstractItemView {
    color: #17233b;
    background: #ffffff;
    border: 1px solid #c8d3e0;
    selection-color: #ffffff;
    selection-background-color: #297bd0;
    outline: none;
}

QTableWidget, QTableView, QTreeWidget, QListView {
    background: #ffffff;
    alternate-background-color: #f8fafc;
    border: 1px solid #dfe6ef;
    border-radius: 7px;
    gridline-color: #e8edf3;
    selection-color: #17233b;
    selection-background-color: #ddebfb;
    outline: none;
}

QTableWidget::item, QTableView::item {
    padding: 7px;
    border-bottom: 1px solid #edf1f5;
}

QHeaderView::section {
    color: #40516c;
    background: #edf2f7;
    border: none;
    border-right: 1px solid #dfe6ef;
    border-bottom: 1px solid #d5deea;
    padding: 8px;
    font-weight: 700;
}

QGroupBox {
    margin-top: 12px;
    padding: 14px 10px 10px 10px;
    background: #ffffff;
    border: 1px solid #dfe6ef;
    border-radius: 8px;
    font-weight: 700;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
}

QProgressBar {
    min-height: 18px;
    color: #24405f;
    background: #e3eaf2;
    border: none;
    border-radius: 8px;
    text-align: center;
}

QProgressBar::chunk {
    background: #16855a;
    border-radius: 8px;
}

QScrollBar:vertical {
    width: 11px;
    background: transparent;
    margin: 2px;
}

QScrollBar::handle:vertical {
    min-height: 28px;
    background: #b9c5d3;
    border-radius: 5px;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    height: 0;
    background: transparent;
}

QToolTip {
    color: #ffffff;
    background: #10213e;
    border: 1px solid #2b456b;
    padding: 5px;
}
"""
