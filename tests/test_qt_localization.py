from __future__ import annotations

import gc
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QLocale, QTranslator
from PySide6.QtWidgets import QApplication, QMessageBox

from ai_laptop_hunter.presentation.theme import apply_application_theme


def test_standard_dialog_buttons_stay_russian_after_gc_on_english_machine() -> None:
    existing = QApplication.instance()
    application = existing if isinstance(existing, QApplication) else QApplication([])
    previous_locale = QLocale()
    QLocale.setDefault(QLocale(QLocale.Language.English))
    try:
        apply_application_theme(application, Path("resources/fonts/Inter-Variable.ttf"))
        apply_application_theme(application, Path("resources/fonts/Inter-Variable.ttf"))
        gc.collect()

        translators = application.findChildren(QTranslator, "cookieFreshRussianQtTranslator")
        assert len(translators) == 1
        assert translators[0].parent() is application
        assert QCoreApplication.translate("QPlatformTheme", "Cancel") == "Отмена"

        dialog = QMessageBox()
        dialog.setStandardButtons(
            QMessageBox.StandardButton.Cancel
            | QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No
        )
        for button, expected in (
            (QMessageBox.StandardButton.Cancel, "Отмена"),
            (QMessageBox.StandardButton.Yes, "Да"),
            (QMessageBox.StandardButton.No, "Нет"),
        ):
            widget = dialog.button(button)
            assert widget is not None
            assert widget.text().replace("&", "") == expected
        dialog.close()
    finally:
        QLocale.setDefault(previous_locale)
