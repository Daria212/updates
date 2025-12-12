import sys
import os
import json
import threading
from functools import partial

import speech_recognition as sr
import pyttsx3
from PySide6.QtWidgets import (
    QApplication, QWidget, QPushButton, QVBoxLayout, QHBoxLayout,
    QLineEdit, QLabel, QComboBox, QGraphicsDropShadowEffect, QScrollArea,
    QFrame, QSizePolicy, QTextEdit
)
from PySide6.QtCore import (
    Qt, QRect, QEasingCurve, QPropertyAnimation, QPoint, QThread, Signal, Slot
)
from PySide6.QtGui import QColor, QCursor

from AARON.AARON import Assistant

# ============== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ДЛЯ JSON ==============
def load_json(path, default=None):
    """
    Загружает JSON файл. Если файл не существует и указано значение по умолчанию,
    создает файл с этим значением.
    """
    if not os.path.exists(path):
        if default is not None:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(default, f, indent=4, ensure_ascii=False)
            return default
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def save_json(path, data):
    """Сохраняет данные в JSON файл с красивым форматированием."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)

# ============== РАБОЧИЕ ПОТОКИ ==============
class AssistantWorker(QThread):
    """
    Рабочий поток для обработки команд ассистента.
    Запускает ассистента в фоновом потоке, чтобы не блокировать интерфейс.
    """
    finished = Signal(str)  # Сигнал об успешном завершении
    error = Signal(str)     # Сигнал об ошибке

    def __init__(self, assistant, text):
        super().__init__()
        self.assistant = assistant  # Экземпляр ассистента
        self.text = text            # Текст команды

    def run(self):
        """Основной метод потока - выполнение команды ассистента."""
        try:
            # Пытаемся получить текстовый ответ от ассистента
            # Если ассистент только выполняет действия без возврата текста,
            # результат будет None
            try:
                result = self.assistant.handle_command(self.text)
            except TypeError:
                # Устаревшая сигнатура ассистента (без возвращаемого значения)
                result = None

            # Отправляем результат только если это непустая строка
            if isinstance(result, str) and result.strip():
                self.finished.emit(result)
            # Для действий без текстового ответа ничего не отправляем
        except Exception as e:
            self.error.emit(str(e))

class RecognizeWorker(QThread):
    """
    Рабочий поток для распознавания голоса.
    Использует библиотеку SpeechRecognition для захвата аудио с микрофона
    и распознавания через Google Speech Recognition.
    """
    finished = Signal(str)  # Сигнал с распознанным текстом
    error = Signal(str)     # Сигнал об ошибке распознавания

    def __init__(self):
        super().__init__()

    def run(self):
        """Основной метод потока - захват и распознавание речи."""
        recognizer = sr.Recognizer()
        try:
            with sr.Microphone() as source:
                # Захват аудио с микрофона (максимум 10 секунд)
                audio = recognizer.listen(source, phrase_time_limit=10)
            # Распознавание через Google с русским языком
            text = recognizer.recognize_google(audio, language="ru-RU")
            self.finished.emit(text)
        except sr.UnknownValueError:
            self.error.emit("Не удалось распознать речь.")
        except sr.RequestError as e:
            self.error.emit(f"Ошибка сервиса распознавания: {e}")
        except Exception as e:
            self.error.emit(str(e))

# ============== КНОПКА С ЭФФЕКТОМ ПРИ НАВЕДЕНИИ ==============
class HoverButton(QPushButton):
    """
    Кастомная кнопка с анимированной тенью при наведении.
    При наведении курсора тень становится больше и мягче.
    """
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        # Настройка тени кнопки
        self._shadow = QGraphicsDropShadowEffect()
        self._shadow.setBlurRadius(10)
        self._shadow.setXOffset(0)
        self._shadow.setYOffset(3)
        self._shadow.setColor(QColor(0,0,0,120))
        self.setGraphicsEffect(self._shadow)
        
        # Анимация изменения размытия тени
        self._hover_anim = QPropertyAnimation(self._shadow, b"blurRadius")
        self._hover_anim.setDuration(160)
        self._hover_anim.setEasingCurve(QEasingCurve.InOutCubic)

    def enterEvent(self, ev):
        """Обработчик входа курсора в область кнопки - увеличиваем тень."""
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._shadow.blurRadius())
        self._hover_anim.setEndValue(20)
        self._hover_anim.start()
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        """Обработчик выхода курсора из области кнопки - уменьшаем тень."""
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._shadow.blurRadius())
        self._hover_anim.setEndValue(10)
        self._hover_anim.start()
        super().leaveEvent(ev)

# ============== ПАНЕЛЬ НАСТРОЕК ==============
class SettingsPanel(QWidget):
    """
    Панель настроек, которая выезжает слева поверх основного интерфейса.
    Содержит настройки темы, модели ИИ и голоса.
    """
    def __init__(self, parent, theme_data, settings_path, overlay_widget):
        super().__init__(parent)
        self.parent_app = parent          # Ссылка на главное приложение
        self.theme_data = theme_data      # Данные о темах
        self.settings_path = settings_path # Путь к файлу настроек
        self.overlay = overlay_widget     # Затемняющий оверлей
        self.panel_open = False           # Флаг открытия панели
        self._is_animating = False        # Флаг анимации
        self._close_requested = False     # Флаг запроса на закрытие
        self._build_widgets()             # Создание виджетов
        self.apply_theme()                # Применение темы

    def _build_widgets(self):
        """Создание и компоновка виджетов панели настроек."""
        self.setObjectName("settings_panel")
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(12,12,12,12)
        self.layout.setSpacing(10)

        # Заголовок панели
        header_layout = QHBoxLayout()
        self.title = QLabel("Настройки")
        header_layout.addWidget(self.title)
        header_layout.addStretch()
        self.close_btn = HoverButton("✕")
        self.close_btn.setFixedSize(34,34)
        self.close_btn.clicked.connect(self.request_close)
        header_layout.addWidget(self.close_btn)
        self.layout.addLayout(header_layout)

        # Выбор темы
        self.layout.addWidget(QLabel("🎨 Тема"))
        self.theme_box = QComboBox()
        self.layout.addWidget(self.theme_box)

        # Выбор модели ИИ
        self.layout.addWidget(QLabel("🧠 Модель"))
        self.model_box = QComboBox()
        self.model_box.addItems(["gpt-3.5-turbo","gpt-4-turbo","gpt-4o"])
        self.layout.addWidget(self.model_box)

        # Выбор голоса для синтеза речи
        self.layout.addWidget(QLabel("🗣 Голос"))
        self.voice_box = QComboBox()
        engine = pyttsx3.init()
        for v in engine.getProperty("voices"):
            self.voice_box.addItem(v.name)
        self.layout.addWidget(self.voice_box)

        self.layout.addStretch()
        
        # Кнопка сохранения
        self.save_btn = HoverButton("💾 Сохранить")
        self.save_btn.setFixedHeight(40)
        self.save_btn.clicked.connect(self._on_save)
        self.layout.addWidget(self.save_btn)

    def apply_theme(self):
        """Применение текущей темы к виджетам панели."""
        t = self.theme_data["themes"][self.theme_data["current_theme"]]
        c = t["colors"]
        p = t["settings_panel"]

        # Стилизация панели
        self.setFixedWidth(p["width"])
        self.setStyleSheet(f"""
            QWidget#settings_panel {{
                background-color: {p.get('background_color', t['window']['background'])};
                border-top-left-radius: {p.get('border_radius', 12)}px;
                border-bottom-left-radius: {p.get('border_radius', 12)}px;
                border-top-right-radius: 0px;
                border-bottom-right-radius: 0px;
                }}
            QLabel {{ color: {p.get('label_color', c.get('text_light'))}; }}
        """)

        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setAutoFillBackground(True)

        palette = self.palette()
        palette.setColor(self.backgroundRole(), QColor(p["background_color"]))
        self.setPalette(palette)

        # Заполнение списка тем (с блокировкой сигналов для избежания рекурсии)
        self.theme_box.blockSignals(True)
        self.theme_box.clear()
        for name, theme_obj in self.theme_data["themes"].items():
            self.theme_box.addItem(f"● {name}", name)
        cur = self.theme_data["current_theme"]
        idx = [self.theme_box.itemData(i) for i in range(self.theme_box.count())].index(cur)
        self.theme_box.setCurrentIndex(idx)
        self.theme_box.blockSignals(False)
        self.theme_box.currentIndexChanged.connect(self._on_theme_selected)

        # Загрузка текущих настроек
        s = load_json(self.settings_path, {})
        self.model_box.setCurrentText(s.get("model", "gpt-3.5-turbo"))
        self.voice_box.setCurrentText(s.get("voice", self.voice_box.currentText()))

        # Стилизация кнопок
        btn_css = f"""
            QPushButton {{
                background-color: {c['accent']};
                color: white;
                border-radius: 12px;
                font-weight: bold;
            }}
            QPushButton:hover {{ background-color: {c['accent_hover']}; }}
        """
        self.save_btn.setStyleSheet(btn_css)
        self.close_btn.setStyleSheet(btn_css)

    @Slot()
    def _on_theme_selected(self, index):
        """Обработчик выбора темы - переключение темы в реальном времени."""
        theme_name = self.theme_box.itemData(index)
        if theme_name:
            self.parent_app.switch_theme(theme_name)

    @Slot()
    def _on_save(self):
        """Сохранение настроек в JSON файл."""
        s = load_json(self.settings_path, {})
        s["model"] = self.model_box.currentText()
        s["voice"] = self.voice_box.currentText()
        s["theme"] = self.theme_data["current_theme"]
        save_json(self.settings_path, s)
        self.parent_app.theme["current_theme"] = self.theme_data["current_theme"]
        save_json(self.parent_app.theme_path, self.parent_app.theme)
        self.request_close()

    def request_close(self):
        """Запрос на закрытие панели (с защитой от рекурсивных вызовов)."""
        if self._close_requested:
            return
        self._close_requested = True
        self.hide_panel()

    def show_panel(self):
        """Показ панели с анимацией выезда."""
        if self.panel_open or self._is_animating:
            return
        
        self._close_requested = False
        self._is_animating = True
        self.panel_open = True
        
        # Показ затемняющего оверлея
        self.overlay.setGeometry(0, 0, self.parent().width(), self.parent().height())
        self.overlay.show()
        self.overlay.raise_()
        self.show()
        self.raise_()

        pw = self.width()
        parent_w = self.parent().width()
        parent_h = self.parent().height()

        # Анимация движения панели
        start_panel = QRect(-pw, 0, pw, parent_h)
        end_panel = QRect(0, 0, pw, parent_h)

        self._anim = QPropertyAnimation(self, b"geometry")
        self._anim.setDuration(260)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.setStartValue(start_panel)
        self._anim.setEndValue(end_panel)
        
        # Анимация прозрачности оверлея
        self._overlay_opacity_anim = QPropertyAnimation(self.overlay, b"windowOpacity")
        self._overlay_opacity_anim.setDuration(260)
        self._overlay_opacity_anim.setStartValue(0.0)
        self._overlay_opacity_anim.setEndValue(1.0)
        self._overlay_opacity_anim.start()

        # Анимация движения оверлея
        start_overlay = QRect(0, 0, parent_w, parent_h)
        end_overlay = QRect(pw, 0, parent_w - pw, parent_h)
        self._overlay_geom_anim = QPropertyAnimation(self.overlay, b"geometry")
        self._overlay_geom_anim.setDuration(260)
        self._overlay_geom_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._overlay_geom_anim.setStartValue(start_overlay)
        self._overlay_geom_anim.setEndValue(end_overlay)
        self._overlay_geom_anim.start()

        # Анимация сжатия основного контента
        start_main = QRect(0, 0, parent_w, parent_h)
        end_main = QRect(pw, 0, parent_w - pw, parent_h)
        self._main_anim = QPropertyAnimation(self.parent_app.main, b"geometry")
        self._main_anim.setDuration(260)
        self._main_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._main_anim.setStartValue(start_main)
        self._main_anim.setEndValue(end_main)
        self._main_anim.start()
        
        def on_show_finished():
            self._is_animating = False
        
        self._anim.finished.connect(on_show_finished)
        self._anim.start()

    def hide_panel(self):
        """Скрытие панели с анимацией."""
        if not self.panel_open or self._is_animating:
            return
        
        self._is_animating = True
        self.panel_open = False

        pw = self.width()
        parent_w = self.parent().width()
        parent_h = self.parent().height()

        # Анимация скрытия панели
        start_panel = QRect(0, 0, pw, parent_h)
        end_panel = QRect(-pw, 0, pw, parent_h)

        self._anim = QPropertyAnimation(self, b"geometry")
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.InCubic)
        self._anim.setStartValue(start_panel)
        self._anim.setEndValue(end_panel)

        # Анимация движения оверлея обратно
        start_overlay = QRect(pw, 0, parent_w - pw, parent_h)
        end_overlay = QRect(0, 0, parent_w, parent_h)
        self._overlay_geom_anim = QPropertyAnimation(self.overlay, b"geometry")
        self._overlay_geom_anim.setDuration(220)
        self._overlay_geom_anim.setEasingCurve(QEasingCurve.InCubic)
        self._overlay_geom_anim.setStartValue(start_overlay)
        self._overlay_geom_anim.setEndValue(end_overlay)
        self._overlay_geom_anim.start()

        # Анимация растягивания основного контента
        start_main = QRect(pw, 0, parent_w - pw, parent_h)
        end_main = QRect(0, 0, parent_w, parent_h)
        self._main_anim = QPropertyAnimation(self.parent_app.main, b"geometry")
        self._main_anim.setDuration(220)
        self._main_anim.setEasingCurve(QEasingCurve.InCubic)
        self._main_anim.setStartValue(start_main)
        self._main_anim.setEndValue(end_main)
        self._main_anim.start()

        def after_animation():
            self.hide()
            # Анимация исчезновения оверлея
            self._overlay_opacity_anim = QPropertyAnimation(self.overlay, b"windowOpacity")
            self._overlay_opacity_anim.setDuration(180)
            self._overlay_opacity_anim.setStartValue(1.0)
            self._overlay_opacity_anim.setEndValue(0.0)
            
            def on_hide_finished():
                self.overlay.hide()
                self._is_animating = False
                self._close_requested = False
            
            self._overlay_opacity_anim.finished.connect(on_hide_finished)
            self._overlay_opacity_anim.start()

        self._anim.finished.connect(after_animation)
        self._anim.start()

# ============== ОКНО С ИЗМЕНЯЕМЫМ РАЗМЕРОМ ==============
class ResizableWidget(QWidget):
    """
    Кастомное окно без рамки с возможностью изменения размера
    путем перетаскивания краев и углов.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        # Ширина зоны захвата для изменения размера
        self.resize_margin = 8
        # Минимальные и максимальные размеры окна
        self.min_width = 400
        self.max_width = 1200
        self.min_height = 500
        self.max_height = 900

        self._resizing = False           # Флаг изменения размера
        self._resize_direction = None    # Направление изменения размера
        self._drag_start_pos = QPoint()  # Начальная позиция перетаскивания
        self._start_geometry = QRect()   # Начальная геометрия окна

        # Включаем отслеживание мыши для изменения курсора
        self.setMouseTracking(True)

    def _get_direction_at(self, pos):
        """
        Определяет направление для изменения размера
        на основе позиции курсора относительно краев окна.
        """
        w = self.width()
        h = self.height()
        m = self.resize_margin

        # Определяем, находится ли курсор у какого-либо края
        left = pos.x() <= m
        right = pos.x() >= (w - m)
        top = pos.y() <= m
        bottom = pos.y() >= (h - m)

        # Определяем направление изменения размера
        if left and top:
            return 'top-left'
        if right and top:
            return 'top-right'
        if left and bottom:
            return 'bottom-left'
        if right and bottom:
            return 'bottom-right'
        if left:
            return 'left'
        if right:
            return 'right'
        if top:
            return 'top'
        if bottom:
            return 'bottom'
        return None

    def _apply_cursor_for_direction(self, direction):
        """Устанавливает соответствующий курсор для направления изменения размера."""
        if direction in ('top-left', 'bottom-right'):
            self.setCursor(QCursor(Qt.SizeFDiagCursor))
        elif direction in ('top-right', 'bottom-left'):
            self.setCursor(QCursor(Qt.SizeBDiagCursor))
        elif direction in ('left', 'right'):
            self.setCursor(QCursor(Qt.SizeHorCursor))
        elif direction in ('top', 'bottom'):
            self.setCursor(QCursor(Qt.SizeVerCursor))
        else:
            self.unsetCursor()

    def mousePressEvent(self, event):
        """Обработчик нажатия кнопки мыши."""
        if event.button() == Qt.LeftButton:
            local_pos = event.pos()
            direction = self._get_direction_at(local_pos)
            self._resize_direction = direction
            self._drag_start_pos = event.globalPos()
            self._start_geometry = QRect(self.geometry())
            if direction:
                # Начинаем изменение размера
                self._resizing = True
            else:
                # Начинаем перемещение окна
                self._resizing = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        """Обработчик движения мыши."""
        local_pos = event.pos()
        global_pos = event.globalPos()

        # Если кнопка не нажата - только меняем курсор
        if not (event.buttons() & Qt.LeftButton) and not self._resizing:
            direction = self._get_direction_at(local_pos)
            self._apply_cursor_for_direction(direction)
            return super().mouseMoveEvent(event)

        # Перемещение окна (если не меняем размер)
        if (event.buttons() & Qt.LeftButton) and not self._resizing and self._resize_direction is None:
            delta = global_pos - self._drag_start_pos
            new_tl = self._start_geometry.topLeft() + delta
            self.move(new_tl)
            return super().mouseMoveEvent(event)

        # Изменение размера окна
        if self._resizing and self._resize_direction:
            dx = global_pos.x() - self._drag_start_pos.x()
            dy = global_pos.y() - self._drag_start_pos.y()

            start = self._start_geometry
            new_rect = QRect(start)

            dir = self._resize_direction

            # Изменение левой границы
            if 'left' in dir:
                new_left = start.left() + dx
                new_width = start.right() - new_left
             
                # Ограничиваем ширину
                new_width = max(self.min_width, min(self.max_width, new_width))
             
                new_left = start.right() - new_width
                new_rect.setLeft(new_left)

            # Изменение правой границы
            if 'right' in dir:
                new_right = start.right() + dx
                new_width = new_right - start.left()
                new_width = max(self.min_width, min(self.max_width, new_width))
                new_right = start.left() + new_width
                new_rect.setRight(new_right)

            # Изменение верхней границы
            if 'top' in dir:
                new_top = start.top() + dy
                new_height = start.bottom() - new_top
                new_height = max(self.min_height, min(self.max_height, new_height))
                new_top = start.bottom() - new_height
                new_rect.setTop(new_top)

            # Изменение нижней границы
            if 'bottom' in dir:
                new_bottom = start.bottom() + dy
                new_height = new_bottom - start.top()
                new_height = max(self.min_height, min(self.max_height, new_height))
                new_bottom = start.top() + new_height
                new_rect.setBottom(new_bottom)

            # Применяем новую геометрию
            self.setGeometry(new_rect)
            return super().mouseMoveEvent(event)

        return super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        """Обработчик отпускания кнопки мыши."""
        if event.button() == Qt.LeftButton:
            self._resizing = False
            self._resize_direction = None
            self.unsetCursor()
        super().mouseReleaseEvent(event)

# ============== ГЛАВНОЕ ПРИЛОЖЕНИЕ ==============
class ThemedApp(ResizableWidget):
    """
    Основной класс приложения - голосового ассистента с графическим интерфейсом.
    Содержит все элементы UI и логику взаимодействия с ассистентом.
    """
    def __init__(self, theme_path, settings_path):
        super().__init__()
        self.theme_path = theme_path
        self.settings_path = settings_path
        
        # Загрузка тем
        self.theme = load_json(self.theme_path)
        if not self.theme:
            raise RuntimeError("theme.json not found or invalid")

        # Загрузка настроек
        s = load_json(self.settings_path, {})
        if s.get("theme"):
            self.theme["current_theme"] = s["theme"]
        self.current_theme_name = self.theme.get("current_theme")
        self.current_theme = self.theme["themes"][self.current_theme_name]

        # Инициализация ассистента
        self.assistant = Assistant("Аарон")
        self.assistant.MODEL = s.get("model", getattr(self.assistant, "MODEL", "gpt-3.5-turbo"))

        self._settings_click_blocked = False  # Защита от множественных кликов
        self._build_ui()                      # Создание интерфейса
        self.apply_theme_all()                # Применение темы

    def _build_ui(self):
        """Создание и компоновка всех виджетов интерфейса."""
        t = self.current_theme
        w = t["window"]["width"]
        h = t["window"]["height"]
        
        # Настройка окна (без рамки, прозрачное)
        self.setWindowFlags(Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setGeometry(120, 120, w, h)

        # Основной виджет с тенью
        self.main = QWidget(self)
        self.main.setGeometry(0, 0, w, h)
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(30)
        shadow.setXOffset(0)
        shadow.setYOffset(6)
        shadow.setColor(QColor(0,0,0,160))
        self.main.setGraphicsEffect(shadow)

        # Затемняющий оверлей для панели настроек
        self.overlay = QWidget(self)
        self.overlay.setGeometry(0,0,w,h)
        self.overlay.setStyleSheet("background-color: rgba(0,0,0,0.0);")
        self.overlay.hide()
        self.overlay.mousePressEvent = self._on_overlay_click

        # Шапка окна (заголовок и кнопки управления)
        header_layout = QHBoxLayout()
        self.settings_btn = HoverButton("☰")
        self.settings_btn.setFixedSize(40,40)
        self.settings_btn.clicked.connect(self.toggle_settings)
        header_layout.addWidget(self.settings_btn)

        self.title_label = QLabel(self.current_theme["header"]["title"])
        header_layout.addWidget(self.title_label)
        header_layout.addStretch()

        # Кнопки управления окном
        self.minimize_btn = HoverButton("−")
        self.minimize_btn.setFixedSize(40,40)
        self.minimize_btn.clicked.connect(self.minimize)
        header_layout.addWidget(self.minimize_btn)

        self.maximize_btn = HoverButton("□")
        self.maximize_btn.setFixedSize(40,40)
        self.maximize_btn.clicked.connect(self.toggle_maximize)
        header_layout.addWidget(self.maximize_btn)

        self.close_btn = HoverButton("✕")
        self.close_btn.setFixedSize(40,40)
        self.close_btn.clicked.connect(self.close)
        header_layout.addWidget(self.close_btn)

        # Область сообщений (чат)
        self.messages_container = QWidget()
        self.messages_layout = QVBoxLayout(self.messages_container)
        self.messages_layout.setAlignment(Qt.AlignTop)
        self.messages_layout.setSpacing(8)
        self.messages_layout.setContentsMargins(0, 4, 0, 4)

        # Прокручиваемая область для сообщений
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.messages_container)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # Поле ввода текста (многострочное)
        self.input_field = QTextEdit()
        self.input_field.setPlaceholderText("Напишите сообщение. Enter — отправить, Shift+Enter — новая строка")
        self.input_field.setFixedHeight(70)
        self.input_field.installEventFilter(self)

        # Кнопки отправки сообщения и голосового ввода
        self.send_btn = HoverButton("⮞")
        self.send_btn.setFixedSize(40,40)
        self.send_btn.clicked.connect(self.send_command)
        self.voice_btn = HoverButton("🎤")
        self.voice_btn.setFixedSize(40,40)
        self.voice_btn.clicked.connect(self.listen_voice)

        # Компоновка элементов ввода
        input_layout = QHBoxLayout()
        input_layout.addWidget(self.input_field)
        input_layout.addWidget(self.voice_btn)
        input_layout.addWidget(self.send_btn)

        # Основной макет приложения
        central = QVBoxLayout(self.main)
        central.setContentsMargins(16, 16, 16, 16)
        central.setSpacing(12)
        central.addLayout(header_layout)
        central.addWidget(self.scroll)
        central.addLayout(input_layout)

        # Панель настроек (изначально скрыта)
        self.settings_panel = SettingsPanel(self, self.theme, self.settings_path, self.overlay)
        self.settings_panel.setGeometry(-self.settings_panel.width(), 0, self.settings_panel.width(), h)
        self.settings_panel.hide()

    def minimize(self):
        """Сворачивание окна."""
        self.showMinimized()

    def toggle_maximize(self):
        """Переключение между полноэкранным и обычным режимом."""
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def resizeEvent(self, event):
        """Обработчик изменения размера окна."""
        super().resizeEvent(event)
        w = self.width()
        h = self.height()
        pw = self.settings_panel.width()
        
        # Корректировка геометрии при изменении размера
        if self.settings_panel.panel_open:
            self.settings_panel.setGeometry(0, 0, pw, h)
            self.main.setGeometry(pw, 0, w - pw, h)
            self.overlay.setGeometry(pw, 0, w - pw, h)
        else:
            self.settings_panel.setGeometry(-pw, 0, pw, h)
            self.main.setGeometry(0, 0, w, h)
            self.overlay.setGeometry(0, 0, w, h)

        # Обновление текста кнопки максимизации
        if hasattr(self, 'maximize_btn'):
            self.maximize_btn.setText("❐" if self.isMaximized() else "□")
        radius = self.current_theme["window"]["border_radius"]
        


    def eventFilter(self, obj, event):
        """Фильтр событий для обработки горячих клавиш."""
        from PySide6.QtCore import QEvent, Qt

        # Обработка Enter для отправки сообщения
        if obj is self.input_field and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Return and not event.modifiers() & Qt.ShiftModifier:
                self.send_command()
                return True
        return super().eventFilter(obj, event)

    def _on_overlay_click(self, event):
        """Обработчик клика по оверлею - закрывает панель настроек."""
        if (self.settings_panel.panel_open and 
            not self.settings_panel._is_animating and
            not self.settings_panel._close_requested):
            self.settings_panel.request_close()

    def apply_theme_all(self):
        """Применение темы ко всем элементам интерфейса."""
        self.current_theme_name = self.theme.get("current_theme", self.current_theme_name)
        self.current_theme = self.theme["themes"][self.current_theme_name]
        t = self.current_theme
        c = t["colors"]

        radius = t['window']['border_radius']

        if self.settings_panel.panel_open:
            # Окно "под панелью": скруглены только правые углы
            main_radius = f"""
                border-top-left-radius: 0px;
                border-bottom-left-radius: 0px;
                border-top-right-radius: {radius}px;
                border-bottom-right-radius: {radius}px;
            """
        else:
             # Полное окно без панели: все углы скруглены
            main_radius = f"border-radius: {radius}px;"


        self.main.setStyleSheet(f"""
            QWidget {{
                background-color: {t['window']['background']};
                {main_radius}
                color: {c['text_light']};
                font-family: {t['window']['font']};
            }}
        """)

        # Заголовок окна
        self.title_label.setText(t["header"]["title"])
        self.title_label.setStyleSheet(f"""
            QLabel {{
                color: {c['accent']};
                background-color: {c['header_bg']};
                padding: 6px 10px;
                border-radius: 8px;
                font-size: {t['header']['font_size']}px;
                font-weight: {t['header']['font_weight']};
            }}
        """)

        # Функция для стилизации кнопок
        def btn_css(fs):
            return f"""
                QPushButton {{
                    background-color: {c['accent']};
                    color: white;
                    border-radius: 8px;
                    font-weight: bold;
                    font-size: {fs}px;
                }}
                QPushButton:hover {{ background-color: {c['accent_hover']}; }}
            """
        
        # Применение стилей к кнопкам
        self.settings_btn.setStyleSheet(btn_css(20))
        self.send_btn.setStyleSheet(btn_css(18))
        self.voice_btn.setStyleSheet(btn_css(18))
        self.minimize_btn.setStyleSheet(btn_css(18))
        self.maximize_btn.setStyleSheet(btn_css(18))
        self.close_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {c['accent_dark']};
                color: white;
                border-radius: 8px;
                font-weight: bold;
                font-size: 18px;
            }}
            QPushButton:hover {{ background-color: {c['accent_hover']}; }}
        """)

        # Поле ввода текста
        self.input_field.setStyleSheet(f"""
            QTextEdit {{
                background-color: {c['input_bg']};
                color: {c['text_light']};
                border-radius: 12px;
                padding: 10px;
                border: 1px solid {c['border']};
            }}
        """)

        # Стилизация скроллбара
        self.scroll.setStyleSheet(f"""
            QScrollBar:vertical {{
                background: transparent;
                width: 10px;
                margin: 0;
                border-radius: 5px;
            }}
            QScrollBar::handle:vertical {{
                background: {c['accent_dark']};
                min-height: 30px;
                border-radius: 5px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {c['accent']};
            }}
            QScrollBar::add-line:vertical,
            QScrollBar::sub-line:vertical {{
                height: 0;
            }}
            QScrollBar::add-page:vertical,
            QScrollBar::sub-page:vertical {{
                background: transparent;
            }}
        """)

        # Стилизация оверлея
        radius = t["window"]["border_radius"]
        overlay_color = t["settings_panel"].get("overlay_color", "rgba(0,0,0,0.45)")

        self.overlay.setStyleSheet(f"""
            background-color: {overlay_color};
            border-radius: {radius}px;
        """)

        # Обновление панели настроек
        self.settings_panel.theme_data = self.theme
        self.settings_panel.apply_theme()

        # Сохранение текущей темы
        self.theme["current_theme"] = self.current_theme_name
        save_json(self.theme_path, self.theme)

    def toggle_settings(self):
        """Переключение видимости панели настроек с защитой от множественных кликов."""
        if self._settings_click_blocked:
            return 
            
        self._settings_click_blocked = True
        
        if self.settings_panel.panel_open:
            self.settings_panel.request_close()
        else:
            self.settings_panel.apply_theme()
            self.settings_panel.show_panel()
        
        # Разблокировка кнопки через короткое время
        from PySide6.QtCore import QTimer
        QTimer.singleShot(300, lambda: setattr(self, '_settings_click_blocked', False))

    def switch_theme(self, theme_name):
        """Переключение темы приложения."""
        if theme_name not in self.theme["themes"]:
            return
        self.theme["current_theme"] = theme_name
        self.current_theme_name = theme_name
        self.apply_theme_all()

    # ============== ЛОГИКА ЧАТА ==============
    def _append_message(self, text, sender="assistant"):
        """
        Добавление сообщения в чат.
        
        Аргументы:
            text (str): Текст сообщения
            sender (str): Тип отправителя: 'user', 'assistant' или 'info'
        """
        c = self.current_theme["colors"]
        bubble = QLabel(text)
        bubble.setWordWrap(True)
        bubble.setTextInteractionFlags(Qt.TextSelectableByMouse)

        # Автоподбор размера пузырька сообщения
        max_bubble_width = 350
        bubble.adjustSize()
        if bubble.sizeHint().width() > max_bubble_width:
            bubble.setMaximumWidth(max_bubble_width)
            bubble.adjustSize()

        # Стилизация в зависимости от отправителя
        if sender == "user":
            bubble.setStyleSheet(f"""
                background-color: {c.get('user_bubble', '#3a3f47')};
                color: {c.get('text_light', 'white')};
                border-radius: 10px;
                padding: 8px;
            """)
        elif sender == "assistant":
            bubble.setStyleSheet(f"""
                background-color: {c.get('assistant_bubble', '#2c2f33')};
                color: {c.get('text_light', 'white')};
                border-radius: 10px;
                padding: 8px;
            """)
        else:  # info - информационные сообщения
            bubble.setStyleSheet(f"background-color: transparent; padding:4px; color:{c.get('muted', '#888888')};")
            bubble.setMaximumWidth(16777215)  # Снимаем ограничение по ширине

        # Создание строки сообщения с выравниванием
        message_row = QWidget()
        message_row.setContentsMargins(16, 0, 16, 0)
        hlayout = QHBoxLayout(message_row)
        hlayout.setContentsMargins(0, 0, 0, 0)
        hlayout.setSpacing(0)

        # Выравнивание в зависимости от отправителя
        if sender == "user":
            hlayout.addStretch(1)
            hlayout.addWidget(bubble)
        elif sender == "assistant":
            hlayout.addWidget(bubble)
            hlayout.addStretch(1)
        else:  # info
            hlayout.addStretch(1)
            hlayout.addWidget(bubble, 0, Qt.AlignHCenter)
            hlayout.addStretch(1)

        # Добавление сообщения в чат
        self.messages_layout.addWidget(message_row)

        # Автопрокрутка к новому сообщению
        scrollbar = self.scroll.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def send_command(self):
        """Отправка текстовой команды ассистенту."""
        text = self.input_field.toPlainText().strip()
        if not text:
            return
        self.input_field.clear()
        # Показываем сообщение пользователя сразу
        self._append_message(text, sender='user')
        # Запускаем ассистента в отдельном потоке
        self.assistant_worker = AssistantWorker(self.assistant, text)
        self.assistant_worker.finished.connect(self._on_assistant_finished)
        self.assistant_worker.error.connect(self._on_assistant_error)
        self.assistant_worker.start()

    @Slot(str)
    def _on_assistant_finished(self, msg):
        """Обработчик успешного ответа от ассистента."""
        self._append_message(msg, sender='assistant')

    @Slot(str)
    def _on_assistant_error(self, err):
        """Обработчик ошибки ассистента."""
        self._append_message(f"⚠ Ошибка: {err}", sender='info')

    def listen_voice(self):
        """Запуск голосового ввода."""
        self._append_message("🎙 Слушаю...", sender='info')
        self.rec_worker = RecognizeWorker()
        self.rec_worker.finished.connect(self._on_recognized)
        self.rec_worker.error.connect(self._on_rec_error)
        self.rec_worker.start()

    @Slot(str)
    def _on_recognized(self, text):
        """Обработка распознанной голосовой команды."""
        # Добавляем распознанный текст как сообщение пользователя
        self._append_message(text, sender='user')
        # Запускаем обработку ассистентом
        self.assistant_worker = AssistantWorker(self.assistant, text)
        self.assistant_worker.finished.connect(self._on_assistant_finished)
        self.assistant_worker.error.connect(self._on_assistant_error)
        self.assistant_worker.start()

    @Slot(str)
    def _on_rec_error(self, err):
        """Обработчик ошибки распознавания речи."""
        self._append_message(f"⚠ {err}", sender='info')


if __name__ == "__main__":
    app = QApplication(sys.argv)
  
    theme_path = "theme.json"
    settings_path = "settings.json"
    
    window = ThemedApp(theme_path, settings_path)
    window.show()
    
    sys.exit(app.exec())
