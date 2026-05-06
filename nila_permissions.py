"""
nila_permissions.py — Sistema centralizado de permissões da Nila.
Controla quais usuários podem executar comandos sensíveis (sistema, arquivo, browser)
via WhatsApp e Discord. Listas persistentes salvas no nila_config.json.
"""

import os
import json

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nila_config.json")

# ══════════════════════════════════════════════════════════════
# CLASSIFICAÇÃO DE COMANDOS
# ══════════════════════════════════════════════════════════════

# Comandos que qualquer usuário pode executar
COMMON_COMMANDS = {
    "memory",          # [MEMORIA: ...]
    "agenda_add",      # [AGENDA: ...]
    "agenda_remove",   # [REMOVER_AGENDA: ...]
    "agenda_list",     # [LISTAR_AGENDA]
    "sticky_note",     # [NOTA: ...]
    "search",          # [BUSCAR: ...]
    "spotify",         # [SPOTIFY: ...]
}

# Comandos restritos a usuários autorizados
SENSITIVE_COMMANDS = {
    "sistema",         # [SISTEMA: ...] — abrir/fechar apps, volume do sistema
    "arquivo",         # [ARQUIVO: ...] — buscar/abrir arquivos no PC
    "browser",         # [BROWSER: ...] — abrir URLs, YouTube, navegador
}

# Nomes de exibição para feedback
SENSITIVE_LABELS = {
    "sistema": "controle do sistema",
    "arquivo": "acesso a arquivos",
    "browser": "controle do navegador",
}


# ══════════════════════════════════════════════════════════════
# CARREGAMENTO DE CONFIG
# ══════════════════════════════════════════════════════════════

def _load_config() -> dict:
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _save_config(config: dict):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[NILA PERMS] Erro ao salvar config: {e}")


def _config_key(platform: str) -> str:
    """Retorna a chave do config para a plataforma."""
    return f"authorized_users_{platform.lower()}"


# ══════════════════════════════════════════════════════════════
# VERIFICAÇÃO DE PERMISSÃO
# ══════════════════════════════════════════════════════════════

def _is_creator(user_id: str) -> bool:
    """Verifica se é o criador (Amaro Silva) — sempre autorizado."""
    low = user_id.lower()
    return "amaro" in low and "silva" in low


def is_authorized(user_id: str, platform: str = "whatsapp") -> bool:
    """Verifica se o usuário está autorizado a executar comandos sensíveis.
    
    Args:
        user_id: Nome do contato (WhatsApp) ou ID numérico (Discord)
        platform: 'whatsapp' ou 'discord'
    
    Returns:
        True se o usuário pode executar comandos sensíveis
    """
    # Criador sempre tem acesso
    if _is_creator(user_id):
        return True
    
    config = _load_config()
    key = _config_key(platform)
    authorized_list = config.get(key, [])
    
    # Para WhatsApp, compara case-insensitive
    if platform.lower() == "whatsapp":
        return any(u.lower() == user_id.lower() for u in authorized_list)
    
    # Para Discord, compara exato (IDs numéricos)
    return user_id in authorized_list


def is_sensitive(action_type: str) -> bool:
    """Verifica se um tipo de ação é sensível."""
    return action_type in SENSITIVE_COMMANDS


# ══════════════════════════════════════════════════════════════
# FILTRAGEM DE AÇÕES
# ══════════════════════════════════════════════════════════════

def filter_actions(actions: list, user_id: str, platform: str = "whatsapp") -> tuple:
    """Filtra ações com base nas permissões do usuário.
    
    Args:
        actions: Lista de ações do extract_tool_actions
        user_id: Identificador do usuário
        platform: 'whatsapp' ou 'discord'
    
    Returns:
        (allowed, denied) — duas listas de ações
    """
    # Interface local = permissão total, sem restrições
    if platform.lower() == "local":
        return actions, []
    
    # Se autorizado na plataforma, tudo passa
    if is_authorized(user_id, platform):
        return actions, []
    
    allowed = []
    denied = []
    
    for action in actions:
        if is_sensitive(action["type"]):
            denied.append(action)
        else:
            allowed.append(action)
    
    if denied:
        denied_types = set(a["type"] for a in denied)
        labels = [SENSITIVE_LABELS.get(t, t) for t in denied_types]
        print(f"[NILA PERMS] Comandos bloqueados para {user_id} ({platform}): {', '.join(labels)}")
    
    return allowed, denied


def get_denied_message(denied_actions: list) -> str:
    """Gera mensagem amigável para comandos bloqueados."""
    if not denied_actions:
        return ""
    
    denied_types = set(a["type"] for a in denied_actions)
    labels = [SENSITIVE_LABELS.get(t, t) for t in denied_types]
    
    if len(labels) == 1:
        return f"Desculpa, mas {labels[0]} é restrito a usuários autorizados. 🔒"
    else:
        items = ", ".join(labels[:-1]) + f" e {labels[-1]}"
        return f"Desculpa, mas {items} são restritos a usuários autorizados. 🔒"


# ══════════════════════════════════════════════════════════════
# GERENCIAMENTO DE USUÁRIOS
# ══════════════════════════════════════════════════════════════

def add_authorized_user(user_id: str, platform: str = "whatsapp") -> bool:
    """Adiciona um usuário à lista de autorizados.
    
    Returns:
        True se adicionou, False se já existia
    """
    config = _load_config()
    key = _config_key(platform)
    
    if key not in config:
        config[key] = []
    
    # Verifica duplicata
    if platform.lower() == "whatsapp":
        if any(u.lower() == user_id.lower() for u in config[key]):
            return False
    else:
        if user_id in config[key]:
            return False
    
    config[key].append(user_id)
    _save_config(config)
    print(f"[NILA PERMS] Usuário autorizado adicionado ({platform}): {user_id}")
    return True


def remove_authorized_user(user_id: str, platform: str = "whatsapp") -> bool:
    """Remove um usuário da lista de autorizados.
    
    Returns:
        True se removeu, False se não encontrou
    """
    config = _load_config()
    key = _config_key(platform)
    
    if key not in config:
        return False
    
    original_len = len(config[key])
    
    if platform.lower() == "whatsapp":
        config[key] = [u for u in config[key] if u.lower() != user_id.lower()]
    else:
        config[key] = [u for u in config[key] if u != user_id]
    
    if len(config[key]) < original_len:
        _save_config(config)
        print(f"[NILA PERMS] Usuário removido ({platform}): {user_id}")
        return True
    
    return False


def list_authorized_users(platform: str = "whatsapp") -> list:
    """Retorna a lista de usuários autorizados para a plataforma."""
    config = _load_config()
    key = _config_key(platform)
    return config.get(key, [])
