from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QScrollArea, QFrame, QToolButton, QApplication
)
from PyQt6.QtCore import Qt, QTimer
from nila_gui.styles import COLORS, get_font
from nila_gui.widgets import (
    ChatBubble, GlassCard, NilaButton, VUMeter, render_icon_to_label
)
from nila_gui.workers import NilaWorker
from nila_gui.vu_meter import VUMeter

try:
    from nila_voice.tts_engine import speak
    _TTS_AVAILABLE = True
except ImportError:
    _TTS_AVAILABLE = False


class ChatTab(QWidget):
    """
    Aba de chat com Nila.

    Melhorias implementadas:
    - ChatBubble com cópia de texto e markdown
    - Scroll automático confiável
    - Sincronização do histórico do chat
    - Tratamento de erros aprimorado
    - Layout limpo e responsivo
    """

    def __init__(self, main_app=None):
        super().__init__()
        self.main_app = main_app
        self.worker = None

        # Histórico: lista de {'role': 'user'|'assistant'|'system', 'content': str}
        self.chat_history = self._build_chat_history()

        self._setup_ui()

    def _build_chat_history(self):
        """Cria histórico inicial."""
        from nila_core.llm_engine import build_chat_history
        return build_chat_history()

    def _setup_ui(self):
        """Configura a interface do chat."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Área de mensagens com scroll
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("""
            QScrollArea {
                background: #1a1a2e;
                border: none;
            }
            QScrollBar:vertical {
                background: #16213e;
                width: 8px;
                margin: 0;
            }
            QScrollBar::handle:vertical {
                background: #0f3460;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical:hover {
                background: #1a3a6e;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
        """)

        self.scroll_widget = QWidget()
        self.scroll_layout = QVBoxLayout(self.scroll_widget)
        self.scroll_layout.setContentsMargins(0, 0, 0, 0)
        self.scroll_layout.setSpacing(0)
        self.scroll_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Container das mensagens
        self.msg_container = QFrame()
        self.msg_container.setStyleSheet("background: transparent;")
        self.msg_layout = QVBoxLayout(self.msg_container)
        self.msg_layout.setContentsMargins(8, 8, 8, 8)
        self.msg_layout.setSpacing(4)
        self.msg_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Stretch para manter mensagens no topo
        self.msg_layout.addStretch()

        self.scroll_layout.addWidget(self.msg_container)
        self.scroll.setWidget(self.scroll_widget)
        layout.addWidget(self.scroll, 1)

        # Indicador "digitando"
        self.lbl_typing = QLabel("")
        self.lbl_typing.setStyleSheet(f"""
            color: {COLORS['text_muted']};
            font-size: 11px;
            padding: 4px 12px;
            border-radius: 10px;
            margin: 4px 12px;
            min-height: 16px;
        """)
        layout.addWidget(self.lbl_typing)

        # Separador
        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {COLORS['border']};")
        layout.addWidget(sep)

        # Área de entrada
        self._setup_input_area(layout)

        # Adiciona mensagem de boas-vindas inicial
        QTimer.singleShot(100, lambda: self._add_message(
            "Olá! Sou a Nila. Como posso te ajudar hoje? 😊",
            is_nila=True
        ))

    def _setup_input_area(self, parent_layout):
        """Configura a área de entrada de texto."""
        input_frame = GlassCard()
        input_frame.setStyleSheet(input_frame.styleSheet() + """
            QFrame#GlassCard {
                border-color: rgba(15, 52, 96, 0.3);
                margin: 8px;
            }
        """)
        input_layout = QHBoxLayout(input_frame)
        input_layout.setContentsMargins(8, 8, 8, 8)
        input_layout.setSpacing(8)

        # Botão de limpar chat
        btn_clear = QToolButton()
        btn_clear.setIcon(QIcon())
        btn_clear.setText("✕")
        btn_clear.setStyleSheet(f"""
            QToolButton {{
                background: transparent;
                border: none;
                color: {COLORS['text_muted']};
                font-size: 16px;
                padding: 4px;
            }}
            QToolButton:hover {{
                color: {COLORS['error']};
            }}
        """)
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.setToolTip("Limpar chat")
        btn_clear.clicked.connect(self._clear_chat)
        input_layout.addWidget(btn_clear)

        # Campo de texto
        self.input_field = QLineEdit()
        self.input_field.setPlaceholderText("Digite sua mensagem... (Enter para enviar, Shift+Enter para nova linha)")
        self.input_field.setFont(get_font(10))
        self.input_field.setStyleSheet(f"""
            QLineEdit {{
                background: transparent;
                border: none;
                color: {COLORS['text_main']};
                padding: 8px 4px;
            }}
            QLineEdit:focus {{
                border: none;
            }}
        """)
        self.input_field.returnPressed.connect(self._handle_send)
        input_layout.addWidget(self.input_field, 1)

        # Botão de enviar
        self.btn_send = NilaButton("Enviar", icon_name="⏵")
        self.btn_send.clicked.connect(self._handle_send)
        input_layout.addWidget(self.btn_send, 0)

        parent_layout.addWidget(input_frame)

    def _handle_send(self):
        """Envia a mensagem pressionando Enter."""
        modifiers = QApplication.keyboardModifiers()
        if modifiers == Qt.KeyboardModifier.ShiftModifier:
            # Shift+Enter cria nova linha
            text_cursor = self.input_field.textCursor()
            text_cursor.insertText("\n")
        else:
            self._send_message()

    def _clear_chat(self):
        """Limpa todas as mensagens da UI e reseta o histórico."""
        # Remove todas as mensagens
        while self.msg_layout.count() > 1:
            item = self.msg_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                while item.layout().count():
                    child = item.layout().takeAt(0)
                    if child.widget():
                        child.widget().deleteLater()

        # Reseta o histórico
        from nila_core.llm_engine import build_chat_history
        self.chat_history = build_chat_history()

        # Adiciona mensagem inicial
        self._add_message("Chat limpo! Como posso ajudar? 😊", is_nila=True)

        # Notifica o app se houver
        if self.main_app and hasattr(self.main_app, 'on_chat_cleared'):
            self.main_app.on_chat_cleared()

    def _add_message(self, text, is_nila=True):
        """Adiciona uma mensagem ao chat.

        Args:
            text: Texto da mensagem (pode conter HTML/rst básico)
            is_nila: True para mensagens da Nila, False para mensagens do usuário
        """
        role = "assistant" if is_nila else "user"
        bubble = ChatBubble(role=role, content=text, is_user=not is_nila)

        row = QHBoxLayout()
        if is_nila:
            row.addWidget(bubble, alignment=Qt.AlignmentFlag.AlignLeft)
            row.addStretch()
        else:
            row.addStretch()
            row.addWidget(bubble, alignment=Qt.AlignmentFlag.AlignRight)

        # Insere antes do stretch final
        self.msg_layout.insertLayout(self.msg_layout.count() - 1, row)

        # Scroll automático
        QTimer.singleShot(50, self._scroll_to_bottom)

    def _scroll_to_bottom(self):
        """Garante scroll automático confiável."""
        vsb = self.scroll.verticalScrollBar()
        vsb.setValue(vsb.maximum())
        # Segundo tentativa após processamento de eventos
        QTimer.singleShot(100, lambda: vsb.setValue(vsb.maximum()))

    def _send_message(self):
        """Envia a mensagem do usuário."""
        text = self.input_field.text().strip()
        if not text:
            return

        # Limpa o campo
        self.input_field.clear()

        # Adiciona na UI
        self._add_message(text, is_nila=False)

        # Atualiza o histórico
        from nila_core.llm_engine import add_to_chat_history
        add_to_chat_history(self.chat_history, "user", text)

        # Indicador de digitação
        self.lbl_typing.setText("Nila está digitando...")
        self.lbl_typing.setStyleSheet(f"""
            color: {COLORS['text_muted']};
            font-size: 11px;
            padding: 4px 12px;
            border-radius: 10px;
            margin: 4px 12px;
            animation: typing-blink 1.5s infinite;
        """)
        self.btn_send.setEnabled(False)

        # Inicia o worker
        self.worker = NilaWorker(text, self.chat_history)
        self.worker.response_ready.connect(self._on_response)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.finished.connect(lambda: self.btn_send.setEnabled(True))
        self.worker.start()

    def _on_response(self, response):
        """Trata a resposta da Nila.

        Args:
            response: Texto da resposta
        """
        self.lbl_typing.setText("")

        # Adiciona a mensagem na UI
        self._add_message(response, is_nila=True)

        # Atualiza o histórico
        from nila_core.llm_engine import add_to_chat_history
        add_to_chat_history(self.chat_history, "assistant", response)

        # TTS
        self._try_speak(response)

    def _on_error(self, error_msg):
        """Trata erro na comunicação.

        Args:
            error_msg: Mensagem de erro
        """
        self.lbl_typing.setText("")

        # Mensagem de erro estilizada
        error_html = (
            f"<b style='color:{COLORS['error']}'>⚠️ Oops!</b> "
            f"{error_msg}"
        )
        self._add_message(error_html, is_nila=True)

        # Log no app
        if self.main_app and hasattr(self.main_app, 'log_error'):
            self.main_app.log_error(error_msg)

    def _try_speak(self, text):
        """Tenta reproduzir o texto via TTS."""
        if not _TTS_AVAILABLE:
            return
        try:
            speak(text)
        except Exception as e:
            print(f"[Chat TTS] Erro: {e}")

    def closeEvent(self, event):
        """Limpa recursos ao fechar."""
        if self.worker and self.worker.isRunning():
            self.worker.quit()
            self.worker.wait()
        event.accept()