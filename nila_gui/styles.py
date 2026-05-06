"""Estilos e cores para a interface Nila."""

COLORS = {
    'bg_main': '#1a1a2e',
    'bg_secondary': '#16213e',
    'bg_card': 'rgba(22, 33, 62, 0.8)',
    'accent_primary': '#0f3460',
    'accent_secondary': '#e94560',
    'accent_tertiary': '#533483',
    'text_main': '#eeeeee',
    'text_secondary': '#b8b8b8',
    'text_muted': '#6c757d',
    'border': '#2a2a4e',
    'success': '#28a745',
    'warning': '#ffc107',
    'error': '#dc3545',
    'info': '#17a2b8',
}

def get_font(size=10, bold=False, italic=False):
    from PyQt6.QtGui import QFont
    from PyQt6.QtCore import Qt
    font = QFont("Segoe UI", size)
    if bold:
        font.setBold(True)
    if italic:
        font.setItalic(True)
    return font