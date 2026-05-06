#!/usr/bin/env python3
"""
Nila - Assistente Virtual
Interface gráfica PyQt6 com múltiplos provedores LLM.

Melhorias:
- Chat com suporte a cópia de texto e markdown
- Scroll automático confiável
- Histórico sincronizado
- Tratamento de erros robusto
"""

import sys
import os
import json
from pathlib import Path

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QTabWidget,
    QLabel, QFrame, QStackedWidget, QHBoxLayout, QPushButton
)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QFont, QIcon, QColor, QPalette

# Adiciona o caminho do projeto
BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))

from nila_gui.styles import COLORS, get_font
from nila_gui.tab_chat import ChatTab
from nila_gui.widgets import VUMeter, GlassCard, NilaButton


class NilaMainWindow(QMainWindow):
    """Janela principal do app Nila."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Nila - Assistente Virtual")
        self.setMinimumSize(800, 600)

        # Configurações
        self.config = self._load_config()
        self._setup_theme()
        self._setup_ui()

        # Logger de erros
        self.error_log = []

    def _load_config(self):
        """Carrega configuração."""
        config_path = BASE_DIR / "config.json"
        default = {"tts_enabled": True, "active_provider": "lm_studio"}
        try:
            if config_path.exists():
                with open(config_path, 'r', encoding='utf-8') as f:
                    return {**default, **json.load(f)}
        except Exception as e:
            print(f"[Config] Erro: {e}")
        return default

    def _setup_theme(self):
        """Configura o tema da aplicação."""
        self.setStyleSheet(f"""
            QMainWindow {{
                background: {COLORS['bg_main']};
            }}
            QTabWidget::pane {{
                border: none;
                background: transparent;
            }}
            QTabWidget::tab-bar {{
                alignment: center;
            }}
            QTabBar::tab {{
                background: {COLORS['bg_secondary']};
                color: {COLORS['text_secondary']};
                padding: 12px 24px;
                border: none;
                font-size: 12px;
                font-weight: 600;
            }}
            QTabBar::tab:selected {{
                background: {COLORS['accent_primary']};
                color: {COLORS['text_main']};
                border-top: 2px solid {COLORS['accent_secondary']};
            }}
            QTabBar::tab:hover {{
                background: {COLORS['accent_tertiary']};
            }}
        """)

    def _setup_ui(self):
        """Configura a interface principal."""
        central = QWidget()
        self.setCentralWidget(central)

        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Header
        header = self._create_header()
        layout.addWidget(header)

        # Área de abas
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet("background: transparent;")

        # Aba de Chat
        self.chat_tab = ChatTab(main_app=self)
        self.tabs.addTab(self.chat_tab, "💬 Chat")

        layout.addWidget(self.tabs, 1)

    def _create_header(self):
        """Cria o cabeçalho."""
        header = GlassCard()
        header.setFixedHeight(60)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(20, 0, 20, 0)

        # Logo
        logo = QLabel("🤖 Nila")
        logo.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        logo.setStyleSheet(f"color: {COLORS['text_main']};")
        layout.addWidget(logo)

        layout.addStretch()

        # Status
        status_frame = QFrame()
        status_layout = QHBoxLayout(status_frame)
        status_layout.setContentsMargins(8, 4, 8, 4)
        status_layout.setSpacing(8)

        self.status_label = QLabel("● Conectado")
        self.status_label.setFont(get_font(9))
        self.status_label.setStyleSheet(f"color: #28a745;")
        status_layout.addWidget(self.status_label)

        layout.addWidget(status_frame)

        return header

    def log_error(self, message):
        """Registra um erro."""
        self.error_log.append(message)
        print(f"[Nila Error] {message}")

    def on_chat_cleared(self):
        """Chamado quando o chat é limpo."""
        print("[Nila] Chat limpo")


def main():
    """Inicia a aplicação."""
    app = QApplication(sys.argv)
    app.setFont(get_font(10))

    window = NilaMainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()