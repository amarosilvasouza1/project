from PyQt6.QtWidgets import (
    QWidget, QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QApplication, QToolButton, QSizePolicy
)
from PyQt6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, QParallelAnimationGroup
from PyQt6.QtGui import QFont, QIcon, QPainter, QColor
import os

try:
    from nila_gui.styles import COLORS, get_font
except ImportError:
    COLORS = {'bg_card': '#1a1a2e', 'accent_primary': '#0f3460', 'text_main': '#eeeeee',
              'accent_secondary': '#e94560', 'text_muted': '#6c757d'}
    def get_font(size=10, bold=False, italic=False):
        font = QFont("Segoe UI", size)
        font.setBold(bold)
        font.setItalic(italic)
        return font

def render_icon_to_label(icon_name, color, size=24):
    """Renderiza ícone customizado para label."""
    icon_map = {
        "nila": "◕",   # Símbolo da Nila
        "user": "○",   # Usuário
        "voice": "🎤",
        "copy": "📋",
        "send": "⏵",
        "clear": "✕",
        "mic": "🎙️",
    }
    label = QLabel(icon_map.get(icon_name, icon_name))
    label.setStyleSheet(f"color: {color}; font-size: {size}px;")
    return label

class GlassCard(QFrame):
    """Card com efeito vidro frosted."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("GlassCard")
        self.setStyleSheet("""
            QFrame#GlassCard {
                background: rgba(22, 33, 62, 0.6);
                border: 1px solid rgba(255, 255, 255, 0.1);
                border-radius: 16px;
                backdrop-filter: blur(10px);
            }
            QFrame#GlassCard[accentBorder="true"] {
                border-color: rgba(15, 52, 96, 0.5);
            }
        """)

class NilaButton(QPushButton):
    """Botão customizado com animação hover."""
    def __init__(self, text="", icon_name=None, icon_color=None, parent=None):
        super().__init__(parent)
        self.setText(text)
        self._icon_name = icon_name
        self._icon_color = icon_color
        self._base_color = icon_color or "#0f3460"
        self.setFont(get_font(11, bold=True))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumHeight(36)
        self._setup_style()

    def _setup_style(self):
        self.setStyleSheet(f"""
            QPushButton {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 {COLORS['accent_primary']},
                    stop:1 {COLORS['accent_tertiary']});
                color: #eeeeee;
                border: none;
                border-radius: 18px;
                padding: 8px 24px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 {COLORS['accent_tertiary']},
                    stop:1 {COLORS['accent_primary']});
            }}
            QPushButton:pressed {{
                padding: 9px 23px 7px 25px;
            }}
            QPushButton:disabled {{
                background: #2a2a4e;
                color: #4a4a6a;
            }}
        """)

    def _create_icon(self):
        if self._icon_name:
            icon = QLabel()
            icon.setText(self._icon_name)
            icon.setStyleSheet(f"color: {self._icon_color}; font-size: 16px;")
            return icon
        return None

class ChatBubble(QFrame):
    """
    Balão de mensagem com suporte a cópia, markdown básico e animações.

    Args:
        role: "user" ou "assistant"
        content: Texto da mensagem
        is_user: True se for mensagem do usuário
        parent: Widget pai
    """
    def __init__(self, role, content, is_user=False, icon=None, icon_color=None, parent=None):
        super().__init__(parent)
        self.role = role
        self.content = content

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(6)

        # Alinhamento
        if not is_user:
            layout.addStretch()

        # Ícone
        icon_label = QLabel(icon or ("○" if is_user else "◕"))
        icon_label.setStyleSheet(f"font-size: 22px; color: {icon_color or (COLORS['text_main'] if is_user else COLORS['accent_primary'])};")
        layout.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)

        # Texto formatado
        formatted = self._format_markdown(content)
        label = QLabel(formatted)
        label.setWordWrap(True)
        label.setFont(get_font(10))
        label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse |
            Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setOpenExternalLinks(True)
        label.setMaximumWidth(520)

        # Botão de cópia
        btn_copy = QPushButton()
        btn_copy.setFixedSize(22, 22)
        btn_copy.setIcon(QIcon())
        btn_copy.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                border: none;
                border-radius: 3px;
                font-size: 12px;
                color: {COLORS['text_muted']};
            }}
            QPushButton:hover {{
                background: rgba(255,255,255,0.1);
                color: {COLORS['text_main']};
            }}
        """)
        btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_copy.setText("📋")
        btn_copy.setToolTip("Copiar mensagem")
        btn_copy.clicked.connect(lambda: self._copy_text(label))

        # Container do balão
        bubble = GlassCard()
        bubble.setStyleSheet(bubble.styleSheet() + f"""
            QFrame#GlassCard {{
                border-color: {COLORS['accent_primary'] if is_user else COLORS['accent_secondary']};
            }}
        """)

        bubble_layout = QHBoxLayout(bubble)
        if is_user:
            bubble_layout.setContentsMargins(12, 8, 12, 8)
        else:
            bubble_layout.setContentsMargins(12, 8, 12, 8)
        bubble_layout.addWidget(label, 1)
        bubble_layout.addWidget(btn_copy, 0, Qt.AlignmentFlag.AlignTop)

        if is_user:
            layout.addWidget(bubble, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            layout.addStretch()
        else:
            layout.addWidget(bubble, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            layout.addStretch()

        self.setStyleSheet("background: transparent;")

        # Animação de fade
        self.setGraphicsEffect(None)
        self.setWindowOpacity(0)
        self._anim = QPropertyAnimation(self, b"windowOpacity")
        self._anim.setDuration(300)
        self._anim.setStartValue(0)
        self._anim.setEndValue(1)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _format_markdown(self, text):
        """Markdown básico para HTML."""
        html = str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        html = html.replace("\n", "<br>")
        html = html.replace("**", "<b>").replace("__", "<b>")
        html = html.replace("_", "<i>").replace("*", "<i>")
        return html

    def _copy_text(self, label):
        """Copia texto para área de transferência."""
        QApplication.clipboard().setText(label.text().replace("<br>", "\n"))

    def showEvent(self, event):
        self._anim.start()
        super().showEvent(event)

class VUMeter(QWidget):
    """Medidor VU circular animado."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(60, 60)
        self._level = 0.0
        self._target = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_animation)
        self._timer.start(16)

    def set_level(self, level):
        self._target = max(0.0, min(1.0, level))

    def _update_animation(self):
        diff = self._target - self._level
        self._level += diff * 0.15
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w // 2, h // 2
        r = min(w, h) // 2 - 4

        # Fundo
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(22, 33, 62, 180))
        painter.drawEllipse(cx - r, cy - r, r * 2, r * 2)

        # Anel externo
        from PyQt6.QtGui import QPen
        pen = QPen(QColor(15, 52, 96))
        pen.setWidth(3)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(cx - r + 3, cy - r + 3, (r - 3) * 2, (r - 3) * 2)

        # Barras
        num_bars = 20
        for i in range(num_bars):
            angle = (i / num_bars) * 6.28318 - 1.57
            bar_h = 4 + self._level * 14
            x1 = cx + (r - 8) * __import__('math').cos(angle)
            y1 = cy + (r - 8) * __import__('math').sin(angle)
            x2 = cx + (r - 8 - bar_h) * __import__('math').cos(angle)
            y2 = cy + (r - 8 - bar_h) * __import__('math').sin(angle)

            alpha = int(100 + self._level * 155)
            color = QColor(233, 69, 96, alpha) if i / num_bars < self._level else QColor(108, 117, 125, 50)
            pen = QPen(color)
            pen.setWidth(2)
            painter.setPen(pen)
            painter.drawLine(x1, y1, x2, y2)

        # Centro
        center_color = QColor(233, 69, 96, int(255 * self._level))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(center_color)
        painter.drawEllipse(cx - 4, cy - 4, 8, 8)