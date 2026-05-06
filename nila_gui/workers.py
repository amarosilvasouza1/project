from PyQt6.QtCore import QThread, pyqtSignal
import traceback
import json
import random
import time

try:
    from nila_core.llm_engine import query_lm_studio, query_ollama, query_openrouter, query_openai, query_google
    _ENGINES_AVAILABLE = True
except ImportError:
    _ENGINES_AVAILABLE = False

class NilaWorker(QThread):
    """Worker assíncrono para processar mensagens da Nila sem bloquear a UI."""
    response_ready = pyqtSignal(str)
    error_occurred = pyqtSignal(str)

    def __init__(self, user_message, chat_history, parent=None):
        super().__init__(parent)
        self.user_message = user_message
        self.chat_history = chat_history
        self.config = {}
        self._load_config()

    def _load_config(self):
        """Carrega configuração atual do LLM."""
        try:
            from nila_core.llm_engine import load_config
            self.config = load_config()
        except Exception:
            self.config = {"active_provider": "lm_studio"}

    def run(self):
        """Processa a mensagem do usuário e gera resposta."""
        try:
            if not _ENGINES_AVAILABLE:
                # Modo fallback: resposta mockada
                time.sleep(0.5)
                responses = [
                    "Olá! Como posso ajudar você hoje? 😊",
                    "Entendi! Vou te ajudar com isso.",
                    "Que interessante! Me conta mais sobre isso.",
                ]
                response = random.choice(responses)
                self.response_ready.emit(response)
                return

            provider = self.config.get("active_provider", "lm_studio")

            if provider == "lm_studio":
                response = query_lm_studio(self.user_message, self.chat_history)
            elif provider == "ollama":
                response = query_ollama(self.user_message, self.chat_history)
            elif provider == "openrouter":
                response = query_openrouter(self.user_message, self.chat_history)
            elif provider == "openai":
                response = query_openai(self.user_message, self.chat_history)
            elif provider == "google":
                response = query_google(self.user_message, self.chat_history)
            else:
                response = query_lm_studio(self.user_message, self.chat_history)

            self.response_ready.emit(response)

        except Exception as e:
            error_msg = f"{type(e).__name__}: {str(e)}"
            self.error_occurred.emit(error_msg)
            print(f"[NilaWorker] Erro: {error_msg}")
            traceback.print_exc()