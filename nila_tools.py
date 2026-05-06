"""
NILA TOOLS - Modulo de Ferramentas Inteligentes
Memoria longa, agenda, notas adesivas e pesquisa inteligente.
"""

import os
import json
import re
import uuid
import threading
import urllib.request
from datetime import datetime, timedelta

# Integração Spotify
try:
    from nila_spotify import spotify_manager
except ImportError:
    spotify_manager = None

# Limite maximo de fatos na memoria
MAX_FACTS = 50
MAX_SUMMARIES = 20

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
NOTES_FILE = os.path.join(BASE_DIR, "nila_notes.json")


def _get_memory_file(user_id="default"):
    if user_id == "default":
        return os.path.join(BASE_DIR, "nila_memory.json")
    safe_id = "".join(c for c in user_id if c.isalnum() or c in " _-")
    return os.path.join(BASE_DIR, f"nila_memory_{safe_id}.json")


def _get_agenda_file(user_id="default"):
    if user_id == "default":
        return os.path.join(BASE_DIR, "nila_agenda.json")
    safe_id = "".join(c for c in user_id if c.isalnum() or c in " _-")
    return os.path.join(BASE_DIR, f"nila_agenda_{safe_id}.json")


# ══════════════════════════════════════════════════════════════
# MEMORIA LONGA
# ══════════════════════════════════════════════════════════════

def load_memory(user_id="default"):
    """Carrega a memoria persistente da Nila."""
    mem_file = _get_memory_file(user_id)
    if os.path.exists(mem_file):
        try:
            with open(mem_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "user_facts": [],
        "preferences": {},
        "conversation_summaries": []
    }


def save_memory(memory, user_id="default"):
    """Salva a memoria persistente."""
    mem_file = _get_memory_file(user_id)
    try:
        with open(mem_file, "w", encoding="utf-8") as f:
            json.dump(memory, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[NILA TOOLS] Erro ao salvar memoria: {e}")


def add_fact(fact_text, user_id="default"):
    """Adiciona um fato sobre o usuario na memoria."""
    memory = load_memory(user_id)
    # Evita duplicatas (verifica similaridade simples)
    fact_lower = fact_text.lower().strip()
    for existing in memory["user_facts"]:
        if existing.lower().strip() == fact_lower:
            return False  # Ja existe
    memory["user_facts"].append(fact_text.strip())
    # Mantém limite
    if len(memory["user_facts"]) > MAX_FACTS:
        memory["user_facts"] = memory["user_facts"][-MAX_FACTS:]
    save_memory(memory, user_id)
    print(f"[NILA MEMORY] Fato salvo para {user_id}: {fact_text}")
    return True


def remove_fact(fact_text, user_id="default"):
    """Remove um fato da memoria."""
    memory = load_memory(user_id)
    fact_lower = fact_text.lower().strip()
    original_len = len(memory["user_facts"])
    memory["user_facts"] = [f for f in memory["user_facts"] if f.lower().strip() != fact_lower]
    if len(memory["user_facts"]) < original_len:
        save_memory(memory, user_id)
        return True
    return False


def get_facts(user_id="default"):
    """Retorna todos os fatos sobre o usuario."""
    memory = load_memory(user_id)
    return memory.get("user_facts", [])


def add_summary(summary_text, user_id="default"):
    """Adiciona um resumo de conversa."""
    memory = load_memory(user_id)
    memory["conversation_summaries"].append({
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "summary": summary_text.strip()
    })
    if len(memory["conversation_summaries"]) > MAX_SUMMARIES:
        memory["conversation_summaries"] = memory["conversation_summaries"][-MAX_SUMMARIES:]
    save_memory(memory, user_id)


def get_memory_context(user_id="default"):
    """Retorna um texto formatado com a memoria do usuario para injetar no system prompt."""
    memory = load_memory(user_id)
    parts = []

    facts = memory.get("user_facts", [])
    if facts:
        parts.append("COISAS QUE VOCE SABE SOBRE O USUARIO:")
        for f in facts:
            parts.append(f"- {f}")

    summaries = memory.get("conversation_summaries", [])
    if summaries:
        # Pega os ultimos 5 resumos
        recent = summaries[-5:]
        parts.append("\nRESUMOS DE CONVERSAS RECENTES:")
        for s in recent:
            parts.append(f"- [{s['date']}] {s['summary']}")

    return "\n".join(parts) if parts else ""


# ══════════════════════════════════════════════════════════════
# AGENDA
# ══════════════════════════════════════════════════════════════

def load_agenda(user_id="default"):
    """Carrega a agenda."""
    ag_file = _get_agenda_file(user_id)
    if os.path.exists(ag_file):
        try:
            with open(ag_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"events": []}


def save_agenda(agenda, user_id="default"):
    """Salva a agenda."""
    ag_file = _get_agenda_file(user_id)
    try:
        with open(ag_file, "w", encoding="utf-8") as f:
            json.dump(agenda, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[NILA TOOLS] Erro ao salvar agenda: {e}")


def add_event(title, dt_str, reminder_minutes=30, user_id="default"):
    """Adiciona um evento na agenda.
    dt_str deve ser no formato 'YYYY-MM-DD HH:MM' ou 'YYYY-MM-DDTHH:MM'.
    """
    agenda = load_agenda(user_id)
    event = {
        "id": str(uuid.uuid4())[:8],
        "title": title.strip(),
        "datetime": dt_str.replace("T", " "),
        "reminder_minutes": reminder_minutes,
        "reminded": False,
        "created": datetime.now().strftime("%Y-%m-%d %H:%M")
    }
    agenda["events"].append(event)
    save_agenda(agenda, user_id)
    print(f"[NILA AGENDA] Evento criado para {user_id}: {title} em {dt_str}")
    return event


def list_events(include_past=False, user_id="default"):
    """Lista eventos da agenda."""
    agenda = load_agenda(user_id)
    now = datetime.now()
    events = []
    for ev in agenda["events"]:
        try:
            ev_dt = datetime.strptime(ev["datetime"], "%Y-%m-%d %H:%M")
            if include_past or ev_dt >= now - timedelta(hours=1):
                events.append(ev)
        except Exception:
            events.append(ev)  # Inclui mesmo se nao conseguir parsear
    # Ordena por data
    events.sort(key=lambda x: x.get("datetime", ""))
    return events


def remove_event(event_id, user_id="default"):
    """Remove um evento da agenda pelo ID ou titulo parcial."""
    agenda = load_agenda(user_id)
    original_len = len(agenda["events"])
    # Tenta por ID primeiro
    agenda["events"] = [e for e in agenda["events"] if e["id"] != event_id]
    if len(agenda["events"]) < original_len:
        save_agenda(agenda, user_id)
        return True
    # Tenta por titulo parcial
    event_id_lower = event_id.lower()
    agenda["events"] = [e for e in agenda["events"] if event_id_lower not in e["title"].lower()]
    if len(agenda["events"]) < original_len:
        save_agenda(agenda, user_id)
        return True
    return False


def format_events_list(user_id="default"):
    """Formata a lista de eventos para exibicao."""
    events = list_events(user_id=user_id)
    if not events:
        return "Sua agenda esta vazia."
    lines = ["Seus eventos:"]
    for ev in events:
        try:
            ev_dt = datetime.strptime(ev["datetime"], "%Y-%m-%d %H:%M")
            # Formata de forma amigavel
            now = datetime.now()
            if ev_dt.date() == now.date():
                day_str = "Hoje"
            elif ev_dt.date() == (now + timedelta(days=1)).date():
                day_str = "Amanha"
            else:
                day_str = ev_dt.strftime("%d/%m/%Y")
            time_str = ev_dt.strftime("%H:%M")
            lines.append(f"  - {ev['title']} | {day_str} as {time_str} (id: {ev['id']})")
        except Exception:
            lines.append(f"  - {ev['title']} | {ev.get('datetime', '?')} (id: {ev['id']})")
    return "\n".join(lines)


def check_reminders():
    """Verifica se algum evento precisa de lembrete. Retorna lista de eventos para lembrar."""
    agenda = load_agenda()
    now = datetime.now()
    reminders = []
    changed = False

    for ev in agenda["events"]:
        if ev.get("reminded", False):
            continue
        try:
            ev_dt = datetime.strptime(ev["datetime"], "%Y-%m-%d %H:%M")
            reminder_dt = ev_dt - timedelta(minutes=ev.get("reminder_minutes", 30))
            if now >= reminder_dt and now < ev_dt + timedelta(minutes=5):
                # Hora do lembrete!
                minutes_left = int((ev_dt - now).total_seconds() / 60)
                reminders.append({
                    "event": ev,
                    "minutes_left": max(minutes_left, 0)
                })
                ev["reminded"] = True
                changed = True
        except Exception:
            pass

    # Remove eventos passados (mais de 1 hora atras)
    new_events = []
    for ev in agenda["events"]:
        try:
            ev_dt = datetime.strptime(ev["datetime"], "%Y-%m-%d %H:%M")
            if ev_dt >= now - timedelta(hours=1):
                new_events.append(ev)
            else:
                changed = True
        except Exception:
            new_events.append(ev)
    agenda["events"] = new_events

    if changed:
        save_agenda(agenda)

    return reminders


# ══════════════════════════════════════════════════════════════
# NOTAS ADESIVAS
# ══════════════════════════════════════════════════════════════

# Cores para notas adesivas
STICKY_COLORS = {
    "amarelo": {"bg": "#fff9c4", "fg": "#5d4037", "header": "#fdd835"},
    "verde":   {"bg": "#c8e6c9", "fg": "#1b5e20", "header": "#66bb6a"},
    "azul":    {"bg": "#bbdefb", "fg": "#0d47a1", "header": "#42a5f5"},
    "rosa":    {"bg": "#f8bbd0", "fg": "#880e4f", "header": "#ec407a"},
    "laranja": {"bg": "#ffe0b2", "fg": "#e65100", "header": "#ffa726"},
}


def load_notes():
    """Carrega notas adesivas salvas."""
    if os.path.exists(NOTES_FILE):
        try:
            with open(NOTES_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"notes": []}


def save_notes(notes_data):
    """Salva notas adesivas."""
    try:
        with open(NOTES_FILE, "w", encoding="utf-8") as f:
            json.dump(notes_data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[NILA TOOLS] Erro ao salvar notas: {e}")


def add_note_data(text, color="amarelo"):
    """Adiciona uma nota ao arquivo de notas."""
    notes = load_notes()
    note = {
        "id": str(uuid.uuid4())[:8],
        "text": text.strip(),
        "color": color,
        "created": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "x": None,  # posicao sera definida ao criar a janela
        "y": None
    }
    notes["notes"].append(note)
    save_notes(notes)
    return note


def remove_note_data(note_id):
    """Remove uma nota pelo ID."""
    notes = load_notes()
    notes["notes"] = [n for n in notes["notes"] if n["id"] != note_id]
    save_notes(notes)


def create_sticky_note_window(root, text, color_name="amarelo", note_id=None,
                                pos_x=None, pos_y=None, on_close_callback=None):
    """Cria uma janela de nota adesiva flutuante.
    
    Args:
        root: janela principal do tkinter
        text: texto da nota
        color_name: nome da cor (amarelo, verde, azul, rosa, laranja)
        note_id: ID da nota (para remover ao fechar)
        pos_x, pos_y: posicao na tela
        on_close_callback: funcao chamada ao fechar a nota
    
    Returns:
        A janela Toplevel criada
    """
    import tkinter as tk
    
    colors = STICKY_COLORS.get(color_name, STICKY_COLORS["amarelo"])
    
    note_win = tk.Toplevel(root)
    note_win.overrideredirect(True)  # Remove bordas do Windows
    note_win.attributes("-topmost", True)  # Sempre no topo
    
    try:
        note_win.attributes("-alpha", 0.93)  # Semi-transparente
    except Exception:
        pass
    
    # Tamanho da nota
    note_width = 280
    note_height = 180
    
    # Posicao: usa posicao fornecida ou aleatoriza
    if pos_x is not None and pos_y is not None:
        note_win.geometry(f"{note_width}x{note_height}+{pos_x}+{pos_y}")
    else:
        import random
        screen_w = root.winfo_screenwidth()
        screen_h = root.winfo_screenheight()
        x = random.randint(100, max(screen_w - note_width - 100, 200))
        y = random.randint(100, max(screen_h - note_height - 200, 200))
        note_win.geometry(f"{note_width}x{note_height}+{x}+{y}")
    
    # Frame principal com borda arredondada simulada
    main_frame = tk.Frame(note_win, bg=colors["bg"], highlightbackground=colors["header"],
                           highlightthickness=2)
    main_frame.pack(fill="both", expand=True)
    
    # Header (barra de titulo arrastavel)
    header = tk.Frame(main_frame, bg=colors["header"], height=28)
    header.pack(fill="x")
    header.pack_propagate(False)
    
    # Icone + titulo
    title_label = tk.Label(header, text="  Nila - Lembrete",
                            font=("Segoe UI", 9, "bold"),
                            fg="white", bg=colors["header"])
    title_label.pack(side="left", padx=(4, 0))
    
    # Hora da criacao
    time_label = tk.Label(header, text=datetime.now().strftime("%H:%M"),
                           font=("Segoe UI", 8),
                           fg="white", bg=colors["header"])
    time_label.pack(side="left", padx=(8, 0))
    
    # Botao fechar
    def _close_note():
        if note_id:
            remove_note_data(note_id)
        if on_close_callback:
            on_close_callback(note_id)
        note_win.destroy()
    
    close_btn = tk.Button(header, text=" X ", font=("Segoe UI", 9, "bold"),
                           fg="white", bg=colors["header"],
                           activebackground="#ff4444", activeforeground="white",
                           relief="flat", cursor="hand2", bd=0,
                           command=_close_note)
    close_btn.pack(side="right", padx=(0, 2))
    
    # Texto da nota
    text_frame = tk.Frame(main_frame, bg=colors["bg"], padx=12, pady=10)
    text_frame.pack(fill="both", expand=True)
    
    text_label = tk.Label(text_frame, text=text,
                           font=("Segoe UI", 11),
                           fg=colors["fg"], bg=colors["bg"],
                           wraplength=note_width - 30,
                           justify="left", anchor="nw")
    text_label.pack(fill="both", expand=True, anchor="nw")
    
    # ---- Arrastar a nota ----
    drag_data = {"x": 0, "y": 0}
    
    def _start_drag(event):
        drag_data["x"] = event.x
        drag_data["y"] = event.y
    
    def _do_drag(event):
        x = note_win.winfo_x() + event.x - drag_data["x"]
        y = note_win.winfo_y() + event.y - drag_data["y"]
        note_win.geometry(f"+{x}+{y}")
        # Atualiza posicao no arquivo
        if note_id:
            try:
                notes = load_notes()
                for n in notes["notes"]:
                    if n["id"] == note_id:
                        n["x"] = x
                        n["y"] = y
                        break
                save_notes(notes)
            except Exception:
                pass
    
    # Arrastar pelo header
    header.bind("<Button-1>", _start_drag)
    header.bind("<B1-Motion>", _do_drag)
    title_label.bind("<Button-1>", _start_drag)
    title_label.bind("<B1-Motion>", _do_drag)
    time_label.bind("<Button-1>", _start_drag)
    time_label.bind("<B1-Motion>", _do_drag)
    
    return note_win


# ══════════════════════════════════════════════════════════════
# PESQUISA INTELIGENTE (decisao via LLM)
# ══════════════════════════════════════════════════════════════

# Keywords explicitas que sempre disparam pesquisa (rapido, sem chamar LLM)
EXPLICIT_SEARCH = re.compile(
    r'\b(pesquis\w*|busc\w*|procur\w*|google|search)\b',
    re.IGNORECASE
)


def should_search_quick(prompt):
    """Verifica rapidamente se o usuario pediu pesquisa explicitamente."""
    return bool(EXPLICIT_SEARCH.search(prompt))


def ask_llm_should_search(prompt, llm_url):
    """Pergunta ao LLM se precisa pesquisar na internet.
    Retorna (should_search: bool, search_query: str)
    """
    try:
        messages = [
            {"role": "system", "content": (
                "Voce e um classificador. O usuario enviou uma mensagem. "
                "Decida se essa mensagem PRECISA de informacoes da internet para ser respondida corretamente. "
                "Responda EXATAMENTE neste formato:\n"
                "PESQUISAR: SIM|NAO\n"
                "QUERY: <termo de busca se SIM, vazio se NAO>\n\n"
                "Exemplos de quando pesquisar: clima, noticias, precos, fatos atuais, pessoas, eventos.\n"
                "Exemplos de quando NAO pesquisar: oi, como voce esta, conta uma piada, conversa casual, "
                "opinioes pessoais, conselhos gerais."
            )},
            {"role": "user", "content": prompt}
        ]

        data = {
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": 60,
            "stream": False
        }

        headers = {"Content-Type": "application/json"}
        req = urllib.request.Request(
            llm_url,
            data=json.dumps(data).encode("utf-8"),
            headers=headers,
            method="POST"
        )

        with urllib.request.urlopen(req, timeout=10) as response:
            result = json.loads(response.read().decode("utf-8"))
            reply = result["choices"][0]["message"]["content"].strip()

            # Parseia resposta
            should = "SIM" in reply.upper().split("QUERY")[0] if "QUERY" in reply.upper() else "SIM" in reply.upper()

            query_match = re.search(r'QUERY:\s*(.+)', reply, re.IGNORECASE)
            query = query_match.group(1).strip() if query_match else prompt

            # Query vazia = usa o prompt original
            if not query or query.lower() in ("vazio", "nao", "n/a", "-", ""):
                query = prompt

            print(f"[NILA SEARCH] LLM decidiu: pesquisar={'SIM' if should else 'NAO'}, query='{query}'")
            return should, query

    except Exception as e:
        print(f"[NILA SEARCH] Erro ao consultar LLM para decisao de pesquisa: {e}")
        # Fallback: nao pesquisa
        return False, prompt


# ══════════════════════════════════════════════════════════════
# PARSER DE ACOES (pos-processamento da resposta do LLM)
# ══════════════════════════════════════════════════════════════

def build_tool_system_prompt(base_personality, user_id="default"):
    """Constroi o system prompt completo com ferramentas e memoria."""
    memory_context = get_memory_context(user_id)
    agenda_context = format_events_list(user_id)

    tools_instructions = (
        "\n\n--- FERRAMENTAS DISPONIVEIS ---\n"
        "Voce tem ferramentas que pode usar colocando TAGS especiais na sua resposta. "
        "As tags NAO aparecao para o usuario, sao processadas internamente.\n\n"
        "1. SALVAR NA MEMORIA - Quando o usuario conta algo pessoal sobre si (nome, gosto, profissao, etc):\n"
        "   Coloque no final da resposta: [MEMORIA: <fato para salvar>]\n"
        "   Exemplo: Se o usuario diz 'meu nome e Carlos', responda normalmente e adicione: [MEMORIA: O nome do usuario e Carlos]\n\n"
        "2. AGENDAR EVENTO - Quando o usuario pede para agendar algo:\n"
        "   [AGENDA: <titulo> | <YYYY-MM-DD HH:MM> | <minutos_lembrete>]\n"
        "   Exemplo: [AGENDA: Dentista | 2026-04-15 14:00 | 30]\n"
        "   Use a data/hora atual como referencia: " + datetime.now().strftime("%Y-%m-%d %H:%M") + "\n"
        "   'amanha' = " + (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d") + "\n"
        "   'depois de amanha' = " + (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d") + "\n\n"
        "3. REMOVER EVENTO - Quando o usuario pede para cancelar algo da agenda:\n"
        "   [REMOVER_AGENDA: <id ou titulo parcial>]\n\n"
        "4. LISTAR AGENDA - Quando o usuario pergunta o que tem na agenda:\n"
        "   [LISTAR_AGENDA]\n\n"
        "5. NOTA ADESIVA - Quando precisa lembrar o usuario de algo visual na tela:\n"
        "   [NOTA: <texto da nota> | <cor: amarelo/verde/azul/rosa/laranja>]\n"
        "   Exemplo: [NOTA: Comprar pao | amarelo]\n"
        "   Use quando o usuario pede lembrete, nota, ou voce acha importante lembrar algo.\n\n"
        "6. PESQUISAR - Se voce nao conhece um jogo, termo, pessoa ou fato, ou se a informacao parecer ser algo atual que voce nao tem no seu treinamento (clima, noticias, lancamentos):\n"
        "   Voce DEVE usar esta ferramenta antes de responder que nao sabe ou nao tem opiniao.\n"
        "   PARE de responder e envie APENAS: [BUSCAR: <termo de busca>]\n"
        "   Nao invente informacao nem diga que nao conhece antes de buscar. Eu buscarei e reenviarei o contexto.\n\n"
        "7. SPOTIFY - Controle de musica. Use quando o usuario pedir para tocar algo, pausar, pular musica ou mudar volume:\n"
        "   [SPOTIFY: tocar | <nome da musica/artista/playlist>]\n"
        "   DICA: Se o usuario quer um artista especifico, use [SPOTIFY: tocar | artista: Nome].\n"
        "   DICA: Se o usuario quer uma playlist, use [SPOTIFY: tocar | playlist: Nome].\n"
        "   DICA: Se o usuario quer uma musica especifica, use [SPOTIFY: tocar | musica: Nome].\n"
        "   [SPOTIFY: pausar]\n"
        "   [SPOTIFY: proxima]    <- usa para: 'passa', 'proxima', 'pula', 'next', 'skip'\n"
        "   [SPOTIFY: anterior]   <- usa para: 'volta', 'anterior', 'back'\n"
        "   [SPOTIFY: volume | <0-100>]  <- SEMPRE usa isso para VOLUME quando o usuario estiver ouvindo musica\n"
        "   Exemplos:\n"
        "   'toca lofi' -> [SPOTIFY: tocar | lofi]\n"
        "   'passa a musica' ou 'proxima' ou 'pula' -> [SPOTIFY: proxima]   <- NUNCA toque outra musica, use proxima!\n"
        "   'volta a musica' -> [SPOTIFY: anterior]\n"
        "   'coloca no volume 50' ou 'aumenta o volume' -> [SPOTIFY: volume | 50]\n"
        "   'volume maximo' -> [SPOTIFY: volume | 100]\n"
        "   'abaixa o volume' -> [SPOTIFY: volume | 30]\n"
        "   REGRA CRITICA: Se o usuario estiver ouvindo musica (Spotify ativo) e pedir 'volume', SEMPRE use [SPOTIFY: volume], NUNCA [SISTEMA: volume_up/down]\n"
        "   REGRA CRITICA: 'passa a musica', 'pula', 'proxima musica' = [SPOTIFY: proxima], NUNCA toque outra musica\n\n"
        "8. SISTEMA - Controle basico do computador (Windows). Use SOMENTE quando NAO houver musica tocando e o usuario pedir volume do sistema, OU pedir para abrir/fechar apps:\n"
        "   - Pedir para abrir/iniciar ou fechar/encerrar um programa\n"
        "   - Pedir para mudar o volume do SISTEMA (quando Spotify NAO estiver tocando)\n"
        "   Comandos:\n"
        "   [SISTEMA: volume_up | <porcentagem, padrao 10>]\n"
        "   [SISTEMA: volume_down | <porcentagem, padrao 10>]\n"
        "   [SISTEMA: abrir_app | <nome do app>]\n"
        "   [SISTEMA: fechar_app | <nome do app>]\n"
        "   Exemplos:\n"
        "   'abre o bloco de notas' -> [SISTEMA: abrir_app | notepad]\n"
        "   'fecha o chrome' -> [SISTEMA: fechar_app | chrome]\n"
        "   'muta o pc' -> [SISTEMA: volume_down | 100]\n"
        "   MULTI-COMANDO: Se o usuario pedir para ABRIR um app E fazer algo nele, use as duas tags juntas:\n"
        "   Exemplo: 'abre o Spotify e toca musica geek' ->\n"
        "      [SISTEMA: abrir_app | spotify] [SPOTIFY: tocar | geek]\n"
        "   O sistema executara automaticamente na ordem certa, esperando o app abrir antes de tocar.\n\n"
        "9. ARQUIVO - Buscar arquivos no computador do usuario. Use quando pedir para encontrar, achar, abrir ou listar arquivos:\n"
        "   [ARQUIVO: buscar | <nome do arquivo ou extensao>]       <- procura o arquivo no PC\n"
        "   [ARQUIVO: abrir | <caminho completo>]                   <- abre um arquivo encontrado\n"
        "   Exemplos:\n"
        "   'acha meu relatorio do mes passado' -> [ARQUIVO: buscar | relatorio]\n"
        "   'onde esta meu arquivo .pdf' -> [ARQUIVO: buscar | *.pdf]\n"
        "   'abre esse arquivo' (com caminho) -> [ARQUIVO: abrir | C:\\caminho\\arquivo.pdf]\n\n"
        "10. BROWSER - Abrir o navegador, pesquisar no YouTube e tocar videos. Use quando pedir para:\n"
        "   - Abrir um site, URL ou o YouTube\n"
        "   - Pesquisar algo no YouTube\n"
        "   - Tocar/ver um video especifico no YouTube\n"
        "   Comandos:\n"
        "   [BROWSER: youtube | <busca>]          <- pesquisa no YouTube e abre o primeiro video\n"
        "   [BROWSER: abrir | <url completa>]     <- abre qualquer site no navegador\n"
        "   Exemplos:\n"
        "   'pesquisa lofi music no youtube' -> [BROWSER: youtube | lofi music]\n"
        "   'abre o youtube' -> [BROWSER: abrir | https://www.youtube.com]\n"
        "   'coloca aquele video de gatos' -> [BROWSER: youtube | gatos engraçados]\n"
        "   'quero ver tutorial de python' -> [BROWSER: youtube | tutorial python]\n"
        "   REGRA: Quando o usuario pedir para VER algo no YouTube, use [BROWSER: youtube | <tema>]\n"
        "   O sistema abrira o Opera (ou navegador padrao) e tocara o primeiro resultado automaticamente.\n\n"
        "REGRAS DAS FERRAMENTAS:\n"
        "- Coloque as tags [MEMORIA], [AGENDA], [SPOTIFY] DEPOIS da sua resposta normal\n"
        "- A tag [BUSCAR] deve ser usada SOZINHA para pesquisa na internet\n"
        "- NUNCA mostre as tags como texto pro usuario, elas sao comandos internos\n"
        "- Use MEMORIA sempre que o usuario contar algo pessoal, incluindo GOSTOS MUSICAIS\n"
        "- Use NOTA quando o usuario pedir lembrete ou para afixar informacao na tela\n"
        "- Quando o usuario pedir musica sem especificar, cheque SUA MEMORIA para gostos e sugira baseado nisso\n"
        "- NUNCA cite links ou URLs na sua fala\n"
        "- CONTEXTO SPOTIFY: Se o usuario pediu musica antes, assuma que qualquer pedido de 'volume', 'passa', 'pula' e relacionado ao Spotify, nao ao sistema\n"
    )

    # Monta o prompt completo
    full_prompt = base_personality

    if memory_context:
        full_prompt += f"\n\n--- SUA MEMORIA SOBRE O USUARIO ---\n{memory_context}"

    if agenda_context and "vazia" not in agenda_context.lower():
        full_prompt += f"\n\n--- AGENDA DO USUARIO ---\n{agenda_context}"

    full_prompt += tools_instructions

    return full_prompt


def extract_tool_actions(ai_reply):
    """Extrai e processa todas as tags de ferramentas da resposta da IA.
    
    Returns:
        (clean_reply, actions) onde:
        - clean_reply: resposta sem as tags
        - actions: lista de dicts com {type, data}
    """
    actions = []
    clean = ai_reply

    # [MEMORIA: ...]
    for match in re.finditer(r'\[MEMORIA:\s*([^\]]+)\]', ai_reply, re.IGNORECASE):
        fact = match.group(1).strip()
        actions.append({"type": "memory", "data": fact})
        clean = clean.replace(match.group(0), "")

    # [AGENDA: titulo | datetime | minutos]
    for match in re.finditer(r'\[AGENDA:\s*([^\]]+)\]', ai_reply, re.IGNORECASE):
        parts = match.group(1).split("|")
        if len(parts) >= 2:
            title = parts[0].strip()
            dt_str = parts[1].strip()
            reminder = int(parts[2].strip()) if len(parts) >= 3 else 30
            actions.append({"type": "agenda_add", "data": {
                "title": title, "datetime": dt_str, "reminder_minutes": reminder
            }})
        clean = clean.replace(match.group(0), "")

    # [REMOVER_AGENDA: ...]
    for match in re.finditer(r'\[REMOVER_AGENDA:\s*([^\]]+)\]', ai_reply, re.IGNORECASE):
        event_id = match.group(1).strip()
        actions.append({"type": "agenda_remove", "data": event_id})
        clean = clean.replace(match.group(0), "")

    # [LISTAR_AGENDA]
    if re.search(r'\[LISTAR_AGENDA\]', ai_reply, re.IGNORECASE):
        actions.append({"type": "agenda_list", "data": None})
        clean = re.sub(r'\[LISTAR_AGENDA\]', '', clean, flags=re.IGNORECASE)

    # [NOTA: texto | cor]
    for match in re.finditer(r'\[NOTA:\s*([^\]]+)\]', ai_reply, re.IGNORECASE):
        parts = match.group(1).split("|")
        text = parts[0].strip()
        color = parts[1].strip().lower() if len(parts) >= 2 else "amarelo"
        if color not in STICKY_COLORS:
            color = "amarelo"
        actions.append({"type": "sticky_note", "data": {"text": text, "color": color}})
        clean = clean.replace(match.group(0), "")

    # [BUSCAR: ...]
    for match in re.finditer(r'\[BUSCAR:\s*([^\]]+)\]', ai_reply, re.IGNORECASE):
        query = match.group(1).strip()
        actions.append({"type": "search", "data": query})
        clean = clean.replace(match.group(0), "")

    # [SPOTIFY: acao | params]
    for match in re.finditer(r'\[SPOTIFY:\s*([^\]]+)\]', ai_reply, re.IGNORECASE):
        content = match.group(1).strip()
        parts = content.split("|")
        action = parts[0].strip().lower()
        param = parts[1].strip() if len(parts) >= 2 else None
        actions.append({"type": "spotify", "data": {"action": action, "param": param}})
        clean = clean.replace(match.group(0), "")

    # [SISTEMA: acao | params]
    for match in re.finditer(r'\[SISTEMA:\s*([^\]]+)\]', ai_reply, re.IGNORECASE):
        content = match.group(1).strip()
        parts = content.split("|")
        action = parts[0].strip().lower()
        param = parts[1].strip() if len(parts) >= 2 else None
        actions.append({"type": "sistema", "data": {"action": action, "param": param}})
        clean = clean.replace(match.group(0), "")

    # [ARQUIVO: acao | param]
    for match in re.finditer(r'\[ARQUIVO:\s*([^\]]+)\]', ai_reply, re.IGNORECASE):
        content = match.group(1).strip()
        parts = content.split("|")
        action = parts[0].strip().lower()
        param = parts[1].strip() if len(parts) >= 2 else None
        actions.append({"type": "arquivo", "data": {"action": action, "param": param}})
        clean = clean.replace(match.group(0), "")

    # [BROWSER: acao | param]
    for match in re.finditer(r'\[BROWSER:\s*([^\]]+)\]', ai_reply, re.IGNORECASE):
        content = match.group(1).strip()
        parts   = content.split("|")
        action  = parts[0].strip().lower()
        param   = parts[1].strip() if len(parts) >= 2 else None
        actions.append({"type": "browser", "data": {"action": action, "param": param}})
        clean = clean.replace(match.group(0), "")

    # Limpa espacos extras
    clean = re.sub(r'\n{3,}', '\n\n', clean).strip()

    return clean, actions


def execute_tool_actions(actions, root=None, sticky_notes_list=None, chat_callback=None, user_id="default"):
    """Executa as acoes de ferramentas extraidas em ordem inteligente.
    Detecta combos multi-comando (ex: abrir Spotify + tocar música) e executa
    sequencialmente com delays quando necessário.

    Args:
        actions: lista de acoes do extract_tool_actions
        root: janela principal tkinter (para notas)
        sticky_notes_list: lista para rastrear janelas de notas
        chat_callback: funcao para enviar mensagens no chat (system msg)

    Returns:
        Lista de mensagens de feedback para o chat
    """
    import time

    feedback = []

    # ── Detecta combo: abrir Spotify + tocar ──────────────────────────────────
    # Se existe [SISTEMA: abrir_app | spotify] E [SPOTIFY: tocar] na mesma resposta,
    # precisa abrir o Spotify primeiro e aguardar antes de enviar o play.
    spotify_open_action  = None
    spotify_play_actions = []  # indices de acoes spotify do tipo tocar
    deferred_indices     = set()  # indices de acoes que serao executadas depois do delay

    for i, action in enumerate(actions):
        if action["type"] == "sistema":
            d = action["data"]
            if "abrir_app" in d.get("action", "") and "spotify" in (d.get("param") or "").lower():
                spotify_open_action = i
        if action["type"] == "spotify" and action["data"].get("action") in ("tocar", "play"):
            spotify_play_actions.append(i)

    # Se abrir Spotify E tocar estao juntos, defere o tocar para depois do delay
    if spotify_open_action is not None and spotify_play_actions:
        deferred_indices = set(spotify_play_actions)

    # ── Executa acoes (exceto as adiadas) ─────────────────────────────────────
    deferred_actions = []
    for i, action in enumerate(actions):
        if i in deferred_indices:
            deferred_actions.append(action)
            continue
        try:
            if action["type"] == "memory":
                added = add_fact(action["data"], user_id=user_id)
                if added:
                    feedback.append(f"Lembrei de: {action['data']}")

            elif action["type"] == "agenda_add":
                data = action["data"]
                event = add_event(data["title"], data["datetime"], data.get("reminder_minutes", 30), user_id=user_id)
                feedback.append(f"Agendado: {data['title']} para {data['datetime']}")

            elif action["type"] == "agenda_remove":
                removed = remove_event(action["data"], user_id=user_id)
                if removed:
                    feedback.append(f"Evento removido da agenda.")
                else:
                    feedback.append(f"Nao encontrei esse evento na agenda.")

            elif action["type"] == "agenda_list":
                agenda_text = format_events_list(user_id=user_id)
                feedback.append(agenda_text)

            elif action["type"] == "sticky_note":
                data = action["data"]
                note_data = add_note_data(data["text"], data.get("color", "amarelo"))
                if root:
                    # Cria a janela no thread principal do tkinter
                    def _create_note(nd=note_data, dt=data):
                        def _on_close(nid):
                            if sticky_notes_list is not None:
                                sticky_notes_list[:] = [n for n in sticky_notes_list if n.get("id") != nid]
                        win = create_sticky_note_window(
                            root, dt["text"], dt.get("color", "amarelo"),
                            note_id=nd["id"], on_close_callback=_on_close
                        )
                        if sticky_notes_list is not None:
                            sticky_notes_list.append({"id": nd["id"], "window": win})
                    root.after(0, _create_note)
                feedback.append(f"Nota criada na tela.")

            elif action["type"] == "spotify":
                if not spotify_manager:
                    feedback.append("Modulo do Spotify nao carregado.")
                else:
                    data = action["data"]
                    act = data["action"]
                    param = data["param"]
                    
                    if "tocar" in act:
                        res = spotify_manager.play(param)
                        feedback.append(res)
                    elif "pausar" in act:
                        res = spotify_manager.pause()
                        feedback.append(res)
                    elif "proxima" in act:
                        res = spotify_manager.next_track()
                        feedback.append(res)
                    elif "anterior" in act:
                        res = spotify_manager.previous_track()
                        feedback.append(res)
                    elif "volume" in act:
                        if param and param.isdigit():
                            res = spotify_manager.set_volume(int(param))
                            feedback.append(res)
                        else:
                            feedback.append("Valor de volume invalido.")

            elif action["type"] == "sistema":
                data = action["data"]
                act = data["action"].lower()
                param = data["param"]
                
                try:
                    import subprocess
                    from pynput.keyboard import Key, Controller
                    kb = Controller()
                    
                    if "volume_up" in act:
                        pct = int(re.search(r'\d+', param).group()) if param and re.search(r'\d+', param) else 10
                        taps = max(1, pct // 2)
                        for _ in range(taps):
                            kb.tap(Key.media_volume_up)
                        feedback.append(f"SISTEMA: Volume aumentado em aproximadamente {pct}%.")
                    
                    elif "volume_down" in act:
                        pct = int(re.search(r'\d+', param).group()) if param and re.search(r'\d+', param) else 10
                        taps = max(1, pct // 2)
                        for _ in range(taps):
                            kb.tap(Key.media_volume_down)
                        feedback.append(f"SISTEMA: Volume diminuido em aproximadamente {pct}%.")
                        
                    elif "abrir_app" in act:
                        if param:
                            app_name  = param.strip()
                            app_lower = app_name.lower()

                            # ── Sites / URLs que devem abrir no navegador ──
                            browser_sites = {
                                "youtube": "https://www.youtube.com",
                                "google":  "https://www.google.com",
                                "gmail":   "https://mail.google.com",
                                "whatsapp web": "https://web.whatsapp.com",
                                "github":  "https://github.com",
                                "twitch":  "https://www.twitch.tv",
                            }
                            if app_lower in browser_sites:
                                url = browser_sites[app_lower]
                                # Tenta Opera primeiro, depois navegador padrao
                                opera_paths = [
                                    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Opera\launcher.exe"),
                                    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Opera GX\launcher.exe"),
                                    r"C:\Program Files\Opera\launcher.exe",
                                ]
                                opera_exe = next((p for p in opera_paths if os.path.exists(p)), None)
                                if opera_exe:
                                    subprocess.Popen([opera_exe, url])
                                else:
                                    os.startfile(url)
                                feedback.append(f"Abrindo {app_name} no navegador.")
                            else:
                                # Mapeamento de aplicativos comuns
                                app_map = {
                                    "steam":            "steam://",
                                    "discord":          "discord:",
                                    "whatsapp":         "whatsapp:",
                                    "spotify":          "spotify:",
                                    "chrome":           "chrome",
                                    "google chrome":    "chrome",
                                    "edge":             "msedge",
                                    "microsoft edge":   "msedge",
                                    "opera":            next((p for p in [
                                        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Opera\launcher.exe"),
                                        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Opera GX\launcher.exe"),
                                        r"C:\Program Files\Opera\launcher.exe",
                                    ] if os.path.exists(p)), "opera"),
                                    "opera gx":         next((p for p in [
                                        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Opera GX\launcher.exe"),
                                        r"C:\Program Files\Opera GX\launcher.exe",
                                    ] if os.path.exists(p)), "opera"),
                                    "bloco de notas":   "notepad",
                                    "notepad":          "notepad",
                                    "calculadora":      "calc",
                                    "cmd":              "cmd",
                                    "painel de controle": "control",
                                    "explorador":       "explorer",
                                    "files":            "explorer",
                                    "paint":            "mspaint",
                                    "word":             "winword",
                                    "excel":            "excel",
                                }
                                target = app_map.get(app_lower, app_name)
                                subprocess.Popen(f'cmd /c start "" "{target}"', shell=True)
                                feedback.append(f"Abrindo {app_name}.")
                        else:
                            feedback.append("Nome do aplicativo nao informado.")

                            
                    elif "fechar_app" in act:
                        if param:
                            import subprocess
                            app_name = param.strip()
                            subprocess.Popen(f'powershell "Stop-Process -Name *{app_name}* -Force -ErrorAction SilentlyContinue"', shell=True)
                            subprocess.Popen(f'taskkill /IM {app_name}.exe /F', shell=True, stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
                            feedback.append(f"SISTEMA: Fechando o aplicativo {app_name}.")
                        else:
                            feedback.append("Nome do aplicativo nao informado.")
                            
                except Exception as e:
                    feedback.append(f"Erro ao executar comando de sistema: {e}")

            elif action["type"] == "arquivo":
                data   = action["data"]
                act    = data["action"].lower()
                param  = (data["param"] or "").strip()

                try:
                    import subprocess
                    import glob as _glob

                    if "buscar" in act:
                        if not param:
                            feedback.append("Informe o nome ou extensao do arquivo para buscar.")
                        else:
                            feedback.append(f"Buscando '{param}' no seu PC...")
                            # Busca nas pastas mais usadas do usuario
                            search_roots = [
                                os.path.expanduser("~\\Desktop"),
                                os.path.expanduser("~\\Documents"),
                                os.path.expanduser("~\\Downloads"),
                                os.path.expanduser("~\\OneDrive"),
                                os.path.expanduser("~"),
                            ]
                            found = []
                            # Normaliza padrao de busca
                            pattern = param if ("*" in param or "." in param) else f"*{param}*"

                            for root_dir in search_roots:
                                if not os.path.exists(root_dir):
                                    continue
                                try:
                                    matches = _glob.glob(
                                        os.path.join(root_dir, "**", pattern),
                                        recursive=True
                                    )
                                    found.extend(matches[:10])  # Limite por pasta
                                    if len(found) >= 15:
                                        break
                                except Exception:
                                    pass

                            if found:
                                # Remove duplicatas
                                found = list(dict.fromkeys(found))[:10]
                                result_lines = [f"Encontrei {len(found)} arquivo(s):"]
                                for f_path in found:
                                    name = os.path.basename(f_path)
                                    short_path = f_path
                                    # Encurta o caminho se for muito longo
                                    if len(f_path) > 60:
                                        short_path = "..." + f_path[-57:]
                                    result_lines.append(f"  {name}  ({short_path})")
                                feedback.append("\n".join(result_lines))
                            else:
                                feedback.append(f"Nao encontrei arquivos com '{param}' nas suas pastas principais (Desktop, Documentos, Downloads, OneDrive).")

                    elif "abrir" in act:
                        if param and os.path.exists(param):
                            subprocess.Popen(f'cmd /c start "" "{param}"', shell=True)
                            feedback.append(f"Abrindo: {os.path.basename(param)}")
                        else:
                            feedback.append(f"Arquivo nao encontrado: {param}")

                except Exception as e:
                    feedback.append(f"Erro ao buscar arquivo: {e}")

            elif action["type"] == "browser":
                data   = action["data"]
                act    = data["action"].lower()
                param  = (data["param"] or "").strip()

                try:
                    import subprocess
                    import urllib.parse

                    # ── Detecta o Opera nos caminhos comuns do Windows ──────────
                    opera_candidates = [
                        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Opera\launcher.exe"),
                        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Opera GX\launcher.exe"),
                        r"C:\Program Files\Opera\launcher.exe",
                        r"C:\Program Files (x86)\Opera\launcher.exe",
                    ]
                    opera_exe = next((p for p in opera_candidates if os.path.exists(p)), None)

                    def _open_url(url):
                        """Abre uma URL no Opera ou no navegador padrao."""
                        print(f"[NILA BROWSER] Abrindo: {url}")
                        if opera_exe:
                            subprocess.Popen([opera_exe, url])
                        else:
                            os.startfile(url)

                    def _youtube_search_first_video(query):
                        """Busca no YouTube e retorna a URL do primeiro video encontrado."""
                        import urllib.request
                        search_url = (
                            "https://www.youtube.com/results?search_query="
                            + urllib.parse.quote(query)
                        )
                        headers = {
                            "User-Agent": (
                                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                "AppleWebKit/537.36 (KHTML, like Gecko) "
                                "Chrome/120.0.0.0 Safari/537.36"
                            ),
                            "Accept-Language": "pt-BR,pt;q=0.9",
                        }
                        try:
                            req = urllib.request.Request(search_url, headers=headers)
                            with urllib.request.urlopen(req, timeout=8) as resp:
                                html = resp.read().decode("utf-8", errors="ignore")
                            # Extrai IDs de vídeo da resposta (formato JSON embutido)
                            video_ids = re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', html)
                            # Remove duplicatas mantendo ordem
                            seen = set()
                            unique_ids = []
                            for vid in video_ids:
                                if vid not in seen:
                                    seen.add(vid)
                                    unique_ids.append(vid)
                            if unique_ids:
                                return f"https://www.youtube.com/watch?v={unique_ids[0]}", True
                        except Exception as e:
                            print(f"[NILA BROWSER] Erro ao buscar YouTube: {e}")
                        # Fallback: abre pagina de busca
                        return search_url, False

                    # ── YouTube ──────────────────────────────────────────────
                    if "youtube" in act:
                        if not param:
                            _open_url("https://www.youtube.com")
                            feedback.append("Abrindo o YouTube.")
                        else:
                            video_url, found_video = _youtube_search_first_video(param)
                            _open_url(video_url)
                            if found_video:
                                feedback.append(f"Abrindo o primeiro video de '{param}' no YouTube.")
                            else:
                                feedback.append(f"Abrindo resultados do YouTube para '{param}'.")

                    # ── Abrir URL generica ────────────────────────────────────
                    elif "abrir" in act or "open" in act:
                        if param:
                            url = param if param.startswith("http") else f"https://{param}"
                            _open_url(url)
                            feedback.append(f"Abrindo: {param}")
                        else:
                            feedback.append("Informe a URL para abrir.")

                except Exception as e:
                    feedback.append(f"Erro ao controlar navegador: {e}")
                    print(f"[NILA BROWSER] Erro: {e}")

        except Exception as e:
            print(f"[NILA TOOLS] Erro ao executar acao {action['type']}: {e}")

    # ── Executa acoes adiadas (Spotify play) depois de um delay ───────────────
    if deferred_actions:
        delay_sec = 5  # Tempo para o Spotify abrir (ajustavel)
        feedback.append(f"Aguardando o Spotify abrir ({delay_sec}s) antes de tocar...")

        def _run_deferred():
            time.sleep(delay_sec)
            for action in deferred_actions:
                try:
                    if action["type"] == "spotify":
                        if not spotify_manager:
                            if chat_callback:
                                chat_callback("Modulo do Spotify nao carregado.")
                            continue
                        d   = action["data"]
                        act = d["action"]
                        par = d["param"]
                        if "tocar" in act:
                            res = spotify_manager.play(par)
                        elif "pausar" in act:
                            res = spotify_manager.pause()
                        elif "proxima" in act:
                            res = spotify_manager.next_track()
                        elif "anterior" in act:
                            res = spotify_manager.previous_track()
                        elif "volume" in act:
                            res = spotify_manager.set_volume(int(par)) if par and par.isdigit() else "Volume invalido"
                        else:
                            res = "Acao Spotify desconhecida."
                        if chat_callback:
                            chat_callback(res)
                        print(f"[NILA TOOLS] Deferred Spotify: {res}")
                except Exception as e:
                    print(f"[NILA TOOLS] Erro na acao adiada: {e}")
                    if chat_callback:
                        chat_callback(f"Erro ao executar acao adiada: {e}")

        threading.Thread(target=_run_deferred, daemon=True).start()

    return feedback
