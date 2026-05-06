import json
import os
from datetime import datetime

# Configuração padrão
DEFAULT_CONFIG = {
    "active_provider": "lm_studio",
    "tts_enabled": True,
    "personas": [],
    "current_persona": None
}

def load_config():
    """Carrega configuração do arquivo config.json."""
    config_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "..", "config.json")
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            return {**DEFAULT_CONFIG, **cfg}
    except FileNotFoundError:
        return DEFAULT_CONFIG
    except Exception as e:
        print(f"[Config] Erro ao carregar config: {e}")
        return DEFAULT_CONFIG

def save_config(config):
    """Salva configuração no arquivo config.json."""
    config_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "..", "config.json")
    try:
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=4, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"[Config] Erro ao salvar config: {e}")
        return False

def build_chat_history(passed_system_message=None, passed_history=None):
    """Cria um histórico de chat inicial."""
    history = passed_history if passed_history is not None else []
    config = load_config()

    persona_message = ""
    if config.get("current_persona"):
        personas = config.get("personas", [])
        for p in personas:
            if p.get("id") == config["current_persona"]:
                persona_message = f"\n\nPersonalidade: {p.get('prompt', '')}"
                break

    system_message = passed_system_message or f"""Você é a Nila, uma assistente virtual inteligente, empática e prestativa.
    Você é desenvolvida pelo OpenClaude e usa o motor llm_engine para processar as respostas.
    Responda de forma natural, com emojis e sem soar robótica.{persona_message}"""

    history.insert(0, {"role": "system", "content": system_message})
    return history

def add_to_chat_history(chat_history, role, content):
    """Adiciona uma mensagem ao histórico de chat.

    Args:
        chat_history: Lista do histórico de chat
        role: "system", "user", ou "assistant"
        content: Texto da mensagem
    """
    chat_history.append({"role": role, "content": content})
    # Mantém limite razoável de histórico
    if len(chat_history) > 50:
        # Remove o system message inicial se existir
        chat_history.pop(1) if len(chat_history) > 1 and chat_history[1]["role"] == "system" else chat_history.pop(1)