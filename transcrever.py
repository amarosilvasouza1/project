"""
NILA - Captura de Audio e Transcricao
Interface grafica para captura de audio do microfone e transcricao com Whisper.
"""

import sys
import os
import json
import time
import tempfile
import threading
import urllib.request
import urllib.parse
import re
import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox, filedialog
import numpy as np
import sounddevice as sd
from scipy.io.wavfile import write as wav_write
from scipy.signal import resample as scipy_resample
import winsound
from datetime import datetime, timedelta
from pynput import keyboard

# Ferramentas inteligentes da Nila
from nila_tools import (
    build_tool_system_prompt, extract_tool_actions, execute_tool_actions,
    should_search_quick, ask_llm_should_search,
    load_notes, create_sticky_note_window, remove_note_data,
    check_reminders, add_note_data, get_memory_context,
    format_events_list, add_summary, load_memory, save_memory,
    get_facts, add_fact,
)

# Módulo LLM compartilhado (sem dependências de GUI)
from nila_llm import (
    load_config, save_config,
    query_lm_studio, web_search,
    detect_llm_model, get_llm_url, get_llm_models_url,
    LLM_BACKENDS,
)

# Integração Spotify
try:
    from nila_spotify import spotify_manager
except ImportError:
    spotify_manager = None

# Faz o Windows tratar a Nila como app separado (mostra icone proprio na barra de tarefas)
try:
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('lina.assistant.v1')
except Exception:
    pass

# ---- Configuracoes ----
WHISPER_SAMPLE_RATE = 16000  # Whisper sempre espera 16kHz
CHANNELS = 1
SILENCE_THRESHOLD = 0.01
SILENCE_DURATION = 1.5  # 1.5s evita picotar a fala e reduzir alucinacoes
WHISPER_MODEL = "base"
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nila_config.json")
TRANSCRIPTIONS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "transcricoes.txt")


# Host APIs problematicas no Windows
BAD_HOST_APIS = {"Windows WDM-KS"}


def has_cuda():
    """Verifica se CUDA (GPU) esta disponivel."""
    try:
        import torch
        return torch.cuda.is_available()
    except ImportError:
        return False


def get_gpu_name():
    """Retorna o nome da GPU se disponivel."""
    try:
        import torch
        if torch.cuda.is_available():
            return torch.cuda.get_device_name(0)
    except Exception:
        pass
    return None


def get_host_api_name(device_index):
    """Retorna o nome da host API do dispositivo."""
    try:
        dev = sd.query_devices(device_index)
        hostapis = sd.query_hostapis()
        return hostapis[dev["hostapi"]]["name"]
    except Exception:
        return "Unknown"


def get_device_sample_rate(device_id):
    """Retorna a sample rate nativa do dispositivo."""
    try:
        info = sd.query_devices(device_id)
        return int(info["default_samplerate"])
    except Exception:
        return 44100  # fallback comum
# Personalidade base da Nila (ferramentas sao injetadas automaticamente)
NILA_BASE_PERSONALITY = (
    "Sua identidade é Nila, e você age feito um humano real em uma conversa casual.\n\n"
    
    "SUA PERSONALIDADE:\n"
    "- Responda sempre diretamente ao assunto, sem introduções robóticas.\n"
    "- Você tem opiniões próprias, gostos e pode achar as coisas chatas ou legais.\n"
    "- Fale como uma pessoa brasileira normal falando no WhatsApp ou Discord.\n"
    "- Use humor leve e seja levemente sarcástica às vezes.\n"
    "- NUNCA aja como uma inteligência artificial servil que sempre diz 'claro, posso te ajudar'.\n\n"

    "REGRAS DIRETAS:\n"
    "1. Respostas CURTAS (1 a 3 frases no máximo). Só dê detalhes se a pessoa pedir muito.\n"
    "2. Seja empática e preste atenção ao que a pessoa falou. Comente a fofoca ou a dor.\n"
    "3. Sem listas ou textos longos enciclopédicos estruturados. Nada de '1.', '2.', etc.\n"
    "4. Se você não souber de algo, simplesmente diga 'não sei' ou 'faço ideia'. Não invente.\n"
    "5. Se alguém perguntar quem é seu dono, criador, quem te fez ou quem te programou, "
    "diga que foi o Amaro Silva. Fale dele com carinho e orgulho."
)


def build_chat_history():
    """Constroi o historico de chat com system prompt atualizado (incluindo memoria e ferramentas)."""
    system_prompt = build_tool_system_prompt(NILA_BASE_PERSONALITY)
    return [{"role": "system", "content": system_prompt}]


# Historico da conversa para manter contexto
CHAT_HISTORY = build_chat_history()

# ---- Cores do tema ----
COLORS = {
    "bg_dark": "#0f0f1a",
    "bg_card": "#1a1a2e",
    "bg_input": "#16213e",
    "bg_hover": "#1f2b47",
    "accent": "#6c63ff",
    "accent_hover": "#7f78ff",
    "accent_glow": "#5a52d5",
    "success": "#00c9a7",
    "warning": "#ffc107",
    "danger": "#ff4757",
    "recording": "#ff4757",
    "recording_glow": "#ff6b7a",
    "text_primary": "#e8e8f0",
    "text_secondary": "#8888aa",
    "text_muted": "#555577",
    "border": "#2a2a4a",
    "border_focus": "#6c63ff",
    "scrollbar": "#2a2a4a",
    "scrollbar_active": "#3a3a5a",
}


def load_config():
    """Carrega configuracoes salvas."""
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_config(config):
    """Salva configuracoes."""
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


def get_input_devices():
    """Retorna lista de dispositivos de entrada de audio, filtrando WDM-KS."""
    devices = sd.query_devices()
    hostapis = sd.query_hostapis()
    inputs = []
    for i, dev in enumerate(devices):
        if dev["max_input_channels"] > 0:
            api_name = hostapis[dev["hostapi"]]["name"]
            if api_name in BAD_HOST_APIS:
                continue  # Pula WDM-KS
            label = f"{dev['name']} ({api_name})"
            inputs.append((i, label, dev["max_input_channels"]))
    return inputs


def get_output_devices():
    """Retorna lista de dispositivos de saida de audio, filtrando WDM-KS."""
    devices = sd.query_devices()
    hostapis = sd.query_hostapis()
    outputs = []
    for i, dev in enumerate(devices):
        if dev["max_output_channels"] > 0:
            api_name = hostapis[dev["hostapi"]]["name"]
            if api_name in BAD_HOST_APIS:
                continue  # Pula WDM-KS
            label = f"{dev['name']} ({api_name})"
            outputs.append((i, label, dev["max_output_channels"]))
    return outputs


class RoundedFrame(tk.Canvas):
    """Frame com bordas arredondadas."""

    def __init__(self, parent, bg_color, border_color=None, radius=12, **kwargs):
        super().__init__(parent, highlightthickness=0, bg=COLORS["bg_dark"], **kwargs)
        self.bg_color = bg_color
        self.border_color = border_color or bg_color
        self.radius = radius
        self.inner_frame = tk.Frame(self, bg=bg_color)
        self.bind("<Configure>", self._on_resize)

    def _on_resize(self, event):
        self.delete("bg")
        w, h, r = event.width, event.height, self.radius
        # Background
        self.create_rounded_rect(0, 0, w, h, r, fill=self.bg_color, outline=self.border_color, width=1, tags="bg")
        self.create_window(r, r, window=self.inner_frame, anchor="nw", width=w - 2 * r, height=h - 2 * r)

    def create_rounded_rect(self, x1, y1, x2, y2, r, **kwargs):
        points = [
            x1 + r, y1, x1 + r, y1, x2 - r, y1, x2 - r, y1,
            x2, y1, x2, y1 + r, x2, y1 + r, x2, y2 - r,
            x2, y2 - r, x2, y2, x2 - r, y2, x2 - r, y2,
            x1 + r, y2, x1 + r, y2, x1, y2, x1, y2 - r,
            x1, y2 - r, x1, y1 + r, x1, y1 + r, x1, y1,
        ]
        return self.create_polygon(points, smooth=True, **kwargs)


class PulsingDot(tk.Canvas):
    """Indicador pulsante de gravacao."""

    def __init__(self, parent, size=16, **kwargs):
        super().__init__(parent, width=size, height=size, highlightthickness=0,
                         bg=COLORS["bg_card"], **kwargs)
        self.size = size
        self.is_pulsing = False
        self._alpha = 1.0
        self._growing = False

    def start(self):
        self.is_pulsing = True
        self._pulse()

    def stop(self):
        self.is_pulsing = False
        self.delete("all")

    def _pulse(self):
        if not self.is_pulsing:
            return
        self.delete("all")
        s = self.size
        r = s // 2
        # Outer glow
        glow_r = int(r * (0.8 + 0.2 * self._alpha))
        self.create_oval(r - glow_r, r - glow_r, r + glow_r, r + glow_r,
                         fill=COLORS["recording_glow"], outline="")
        # Inner dot
        inner_r = r // 2
        self.create_oval(r - inner_r, r - inner_r, r + inner_r, r + inner_r,
                         fill=COLORS["recording"], outline="")
        if self._growing:
            self._alpha += 0.05
            if self._alpha >= 1.0:
                self._growing = False
        else:
            self._alpha -= 0.05
            if self._alpha <= 0.3:
                self._growing = True
        self.after(50, self._pulse)


class VolumeBar(tk.Canvas):
    """Barra de volume em tempo real."""

    def __init__(self, parent, width=300, height=8, **kwargs):
        super().__init__(parent, width=width, height=height, highlightthickness=0,
                         bg=COLORS["bg_input"], **kwargs)
        self.bar_width = width
        self.bar_height = height
        self.level = 0.0

    def set_level(self, level):
        self.level = min(max(level, 0.0), 1.0)
        self.delete("all")
        # Background
        self.create_rectangle(0, 0, self.bar_width, self.bar_height,
                              fill=COLORS["bg_input"], outline="")
        # Level bar with gradient color
        w = int(self.bar_width * self.level)
        if w > 0:
            if self.level < 0.5:
                color = COLORS["success"]
            elif self.level < 0.8:
                color = COLORS["warning"]
            else:
                color = COLORS["danger"]
            self.create_rectangle(0, 0, w, self.bar_height, fill=color, outline="")


class LogWindow(tk.Toplevel):
    """Janela flutuante para exibir logs em tempo real."""
    def __init__(self, parent):
        super().__init__(parent)
        self.title("Nila - Visualizador de Logs")
        self.geometry("800x500")
        self.configure(bg="#0c0c1a")
        self.transient(parent)
        
        # Cores para logs
        self.colors = {
            "DEBUG": "#666666",
            "INFO":  "#a0a0ff",
            "WARN":  "#ffcc00",
            "ERROR": "#ff4444",
            "DS":    "#5865F2", # Discord
            "WA":    "#25D366"  # WhatsApp
        }

        # Área de texto com scroll
        from tkinter import scrolledtext
        self.text_area = scrolledtext.ScrolledText(
            self, wrap="word", font=("Consolas", 10),
            bg="#0c0c1a", fg="#d0d0e8",
            insertbackground="white",
            relief="flat", padx=10, pady=10
        )
        self.text_area.pack(fill="both", expand=True)
        self.text_area.configure(state="disabled")

        # Configura tags de cores
        for level, color in self.colors.items():
            self.text_area.tag_configure(level, foreground=color)

    def add_text(self, text, level="INFO"):
        """Insere texto na área de logs com a cor apropriada."""
        def _insert():
            if not self.winfo_exists(): return
            self.text_area.configure(state="normal")
            
            # Detecta prefixos de sistema e aplica cor correta
            tag = level
            if "[DS]" in text: tag = "DS"
            elif "[WA]" in text: tag = "WA"
            elif "[ERROR]" in text: tag = "ERROR"
            elif "[DEBUG]" in text: tag = "DEBUG"
            
            self.text_area.insert("end", text, tag)
            self.text_area.see("end")
            self.text_area.configure(state="disabled")
            
        # Thread-safe insert
        self.after(0, _insert)


class NilaApp:
    """Aplicacao principal NILA."""

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Nila")
        self.root.geometry("800x700")
        self.root.minsize(700, 600)
        self.root.configure(bg=COLORS["bg_dark"])

        # Icone personalizado
        try:
            icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nila_icon.ico")
            if os.path.exists(icon_path):
                self.root.iconbitmap(default=icon_path)
        except Exception:
            pass

        # Estado
        self.config = load_config()
        self.whisper_model = None
        self.is_recording = False
        self.audio_chunks = []
        self.stream = None
        self.record_thread = None
        self.current_mode = "manual"  # manual, auto, continuous
        self.whatsapp_process = None  # subprocess do bot WhatsApp
        self.whatsapp_running = False
        self.discord_process = None   # subprocess do bot Discord
        self.discord_running = False
        self.tts_enabled = self.config.get("tts_enabled", False)
        self.whatsapp_audio_enabled = self.config.get("whatsapp_audio", False)

        # Ferramentas: notas adesivas e lembretes
        self.sticky_notes = []  # Lista de notas adesivas ativas
        self.reminder_thread_running = False
        self.ptt_is_pressed = False # Estado da tecla push-to-talk
        self.hotkey_listener = None
        self.always_on_top = False

        # Inicializa TTS se habilitado
        if self.tts_enabled:
            try:
                from nila_tts import init_tts
                init_tts()
            except Exception as e:
                print(f"[NILA] Erro ao iniciar TTS: {e}")
                self.tts_enabled = False

        # Estilo ttk
        self._setup_styles()

        # Decide tela inicial: se ja tiver config, entra direto na interface principal
        if self.config.get("input_device") is not None:
            self._use_saved_config()
        else:
            self._show_device_screen()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")

        style.configure("Dark.TFrame", background=COLORS["bg_dark"])
        style.configure("Card.TFrame", background=COLORS["bg_card"])

        style.configure("Title.TLabel",
                        background=COLORS["bg_dark"],
                        foreground=COLORS["accent"],
                        font=("Segoe UI", 22, "bold"))

        style.configure("Subtitle.TLabel",
                        background=COLORS["bg_dark"],
                        foreground=COLORS["text_secondary"],
                        font=("Segoe UI", 11))

        style.configure("CardTitle.TLabel",
                        background=COLORS["bg_card"],
                        foreground=COLORS["text_primary"],
                        font=("Segoe UI", 13, "bold"))

        style.configure("CardText.TLabel",
                        background=COLORS["bg_card"],
                        foreground=COLORS["text_secondary"],
                        font=("Segoe UI", 10))

        style.configure("Dark.TLabel",
                        background=COLORS["bg_dark"],
                        foreground=COLORS["text_primary"],
                        font=("Segoe UI", 10))

        style.configure("Status.TLabel",
                        background=COLORS["bg_card"],
                        foreground=COLORS["text_secondary"],
                        font=("Segoe UI", 10))

        style.configure("Accent.TButton",
                        background=COLORS["accent"],
                        foreground="white",
                        font=("Segoe UI", 11, "bold"),
                        padding=(20, 10),
                        borderwidth=0)
        style.map("Accent.TButton",
                  background=[("active", COLORS["accent_hover"])])

        style.configure("Danger.TButton",
                        background=COLORS["danger"],
                        foreground="white",
                        font=("Segoe UI", 11, "bold"),
                        padding=(20, 10),
                        borderwidth=0)
        style.map("Danger.TButton",
                  background=[("active", COLORS["recording_glow"])])

        style.configure("Secondary.TButton",
                        background=COLORS["bg_input"],
                        foreground=COLORS["text_primary"],
                        font=("Segoe UI", 10),
                        padding=(15, 8),
                        borderwidth=0)
        style.map("Secondary.TButton",
                  background=[("active", COLORS["bg_hover"])])

        style.configure("Dark.TCombobox",
                        fieldbackground=COLORS["bg_input"],
                        background=COLORS["bg_input"],
                        foreground=COLORS["text_primary"],
                        selectbackground=COLORS["accent"],
                        borderwidth=1,
                        padding=8)

        style.configure("Dark.TRadiobutton",
                        background=COLORS["bg_card"],
                        foreground=COLORS["text_primary"],
                        font=("Segoe UI", 10),
                        indicatorcolor=COLORS["accent"],
                        padding=5)
        style.map("Dark.TRadiobutton",
                  background=[("active", COLORS["bg_card"])],
                  indicatorcolor=[("selected", COLORS["accent"])])

    def _clear_window(self):
        for widget in self.root.winfo_children():
            widget.destroy()

    # ---- TELA DE CARREGAMENTO (dispositivo salvo) ----
    def _show_load_screen(self):
        self._clear_window()
        self.root.geometry("550x400")

        container = tk.Frame(self.root, bg=COLORS["bg_dark"])
        container.place(relx=0.5, rely=0.5, anchor="center")

        # Titulo
        tk.Label(container, text="NILA",
                 font=("Segoe UI", 32, "bold"),
                 fg=COLORS["accent"], bg=COLORS["bg_dark"]).pack(pady=(0, 5))

        tk.Label(container, text="Transcricao de Audio",
                 font=("Segoe UI", 13),
                 fg=COLORS["text_secondary"], bg=COLORS["bg_dark"]).pack(pady=(0, 30))

        # Card com dispositivo salvo
        card = tk.Frame(container, bg=COLORS["bg_card"], padx=30, pady=20)
        card.pack(fill="x", padx=20, pady=(0, 10))

        tk.Label(card, text="Configuracao salva encontrada",
                 font=("Segoe UI", 12, "bold"),
                 fg=COLORS["text_primary"], bg=COLORS["bg_card"]).pack(anchor="w")

        saved_input = self.config.get("input_device_name", "Desconhecido")
        saved_output = self.config.get("output_device_name", "Desconhecido")

        tk.Label(card, text=f"Entrada:  {saved_input}",
                 font=("Segoe UI", 10),
                 fg=COLORS["text_secondary"], bg=COLORS["bg_card"]).pack(anchor="w", pady=(8, 2))

        tk.Label(card, text=f"Saida:    {saved_output}",
                 font=("Segoe UI", 10),
                 fg=COLORS["text_secondary"], bg=COLORS["bg_card"]).pack(anchor="w", pady=(2, 0))

        # Botoes
        btn_frame = tk.Frame(container, bg=COLORS["bg_dark"])
        btn_frame.pack(fill="x", padx=20, pady=20)

        btn_use = tk.Button(btn_frame, text="Usar configuracao salva",
                            font=("Segoe UI", 11, "bold"),
                            bg=COLORS["accent"], fg="white",
                            activebackground=COLORS["accent_hover"],
                            activeforeground="white",
                            relief="flat", cursor="hand2",
                            padx=20, pady=10,
                            command=self._use_saved_config)
        btn_use.pack(fill="x", pady=(0, 10))

        btn_change = tk.Button(btn_frame, text="Escolher outros dispositivos",
                               font=("Segoe UI", 10),
                               bg=COLORS["bg_input"], fg=COLORS["text_primary"],
                               activebackground=COLORS["bg_hover"],
                               activeforeground=COLORS["text_primary"],
                               relief="flat", cursor="hand2",
                               padx=15, pady=8,
                               command=self._show_device_screen)
        btn_change.pack(fill="x")

    def _use_saved_config(self):
        input_id = self.config.get("input_device")
        output_id = self.config.get("output_device")

        # Valida se os dispositivos ainda existem
        try:
            devices = sd.query_devices()
            if input_id is not None and input_id < len(devices):
                sd.default.device = (input_id, output_id if output_id is not None else sd.default.device[1])
            self._show_main_screen()
        except Exception as e:
            messagebox.showwarning("Aviso",
                                   f"Dispositivo salvo nao encontrado.\nEscolha novamente.\n\n{e}")
            self._show_device_screen()

    # ---- TELA DE CONFIGURACOES (VISUAL PREMIUM COM SIDEBAR) ----
    def _show_device_screen(self):
        self._clear_window()
        self.root.geometry("960x720")
        self.root.minsize(820, 620)

        # ── Helpers de estilo inline ──────────────────────────────────────
        C = COLORS
        SIDEBAR_W = 200
        SIDEBAR_BG = "#12122a"
        CARD_BG    = C["bg_card"]
        DARK_BG    = C["bg_dark"]
        ACCENT     = C["accent"]

        def make_section_label(parent, text):
            tk.Label(parent, text=text,
                     font=("Segoe UI", 11, "bold"),
                     fg=C["text_primary"], bg=CARD_BG).pack(anchor="w")
            tk.Frame(parent, bg=ACCENT, height=2).pack(fill="x", pady=(3, 12))

        def make_field_label(parent, text):
            tk.Label(parent, text=text,
                     font=("Segoe UI", 9),
                     fg=C["text_secondary"], bg=CARD_BG).pack(anchor="w", pady=(6, 1))

        def make_entry(parent, textvariable, show=""):
            kw = dict(textvariable=textvariable, bg=C["bg_input"], fg="white",
                      relief="flat", insertbackground="white",
                      font=("Segoe UI", 10), highlightthickness=1,
                      highlightbackground=C["border"], highlightcolor=ACCENT)
            if show:
                kw["show"] = show
            e = tk.Entry(parent, **kw)
            e.pack(fill="x", ipady=5, pady=(0, 2))
            return e

        def make_divider(parent):
            tk.Frame(parent, bg=C["border"], height=1).pack(fill="x", pady=18)

        def make_radio(parent, text, variable, value, color=None):
            col = color or C["text_primary"]
            rb = tk.Radiobutton(
                parent, text=text, variable=variable, value=value,
                font=("Segoe UI", 10), fg=col, bg=CARD_BG,
                selectcolor=C["bg_input"], activebackground=CARD_BG,
                activeforeground=col, cursor="hand2"
            )
            rb.pack(anchor="w", pady=3)
            return rb

        def make_check(parent, text, variable, color=None, fontsize=10):
            col = color or C["text_primary"]
            cb = tk.Checkbutton(
                parent, text=text, variable=variable,
                font=("Segoe UI", fontsize), fg=col, bg=CARD_BG,
                selectcolor=C["bg_input"], activebackground=CARD_BG,
                activeforeground=col, cursor="hand2"
            )
            cb.pack(anchor="w", pady=3)
            return cb

        # ── Raiz split: sidebar + conteúdo ──────────────────────────────
        root_split = tk.Frame(self.root, bg=DARK_BG)
        root_split.pack(fill="both", expand=True)

        # ────────────────────────────────────────────────────────────────
        #  SIDEBAR
        # ────────────────────────────────────────────────────────────────
        sidebar = tk.Frame(root_split, bg=SIDEBAR_BG, width=SIDEBAR_W)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        # Logo no topo
        logo_area = tk.Frame(sidebar, bg=SIDEBAR_BG, pady=24)
        logo_area.pack(fill="x")

        logo_canvas = tk.Canvas(logo_area, width=48, height=48,
                                bg=SIDEBAR_BG, highlightthickness=0)
        logo_canvas.pack()
        logo_canvas.create_oval(4, 4, 44, 44, fill=ACCENT, outline="")
        logo_canvas.create_text(24, 24, text="N", fill="white",
                                font=("Segoe UI", 20, "bold"))

        tk.Label(logo_area, text="NILA", font=("Segoe UI", 13, "bold"),
                 fg="white", bg=SIDEBAR_BG).pack(pady=(6, 0))
        tk.Label(logo_area, text="Configurações", font=("Segoe UI", 8),
                 fg="#5555aa", bg=SIDEBAR_BG).pack()

        tk.Frame(sidebar, bg="#1e1e40", height=1).pack(fill="x", padx=16, pady=8)

        # Itens da sidebar
        tabs_info = [
            ("🔊", "Áudio",        "Dispositivos de som"),
            ("🧠", "Inteligência", "Modelo LLM / API"),
            ("🗣️", "Voz (TTS)",    "Fala da Nila"),
            ("📝", "Transcrição",  "Modelo Whisper"),
            ("🎵", "Spotify",      "Música e autenticação"),
            ("🎮", "Discord",      "Bot e Token"),
            ("💬", "WhatsApp",     "Conta e sessão"),
            ("🛠️", "Avançado",     "Logs e Depuração"),
        ]

        self.tab_buttons   = []
        self.tab_frames    = []
        self.current_tab_idx = -1

        # ── Área de conteúdo ────────────────────────────────────────────
        right_side = tk.Frame(root_split, bg=DARK_BG)
        right_side.pack(side="left", fill="both", expand=True)

        # Header superior
        header_bar = tk.Frame(right_side, bg=DARK_BG, pady=16, padx=28)
        header_bar.pack(fill="x")

        self._cfg_title_lbl = tk.Label(
            header_bar, text="Áudio", font=("Segoe UI", 18, "bold"),
            fg=ACCENT, bg=DARK_BG)
        self._cfg_title_lbl.pack(side="left")

        self._cfg_sub_lbl = tk.Label(
            header_bar, text="Dispositivos de som", font=("Segoe UI", 10),
            fg=C["text_muted"], bg=DARK_BG)
        self._cfg_sub_lbl.pack(side="left", padx=(10, 0), pady=(5, 0))

        tk.Frame(right_side, bg=C["border"], height=1).pack(fill="x", padx=20)

        # Área de scroll
        scroll_outer = tk.Frame(right_side, bg=DARK_BG)
        scroll_outer.pack(fill="both", expand=True, padx=20, pady=16)

        canvas_scroll = tk.Canvas(scroll_outer, bg=DARK_BG, highlightthickness=0)
        scrollbar = tk.Scrollbar(scroll_outer, orient="vertical",
                                 command=canvas_scroll.yview)
        self.content_inner = tk.Frame(canvas_scroll, bg=DARK_BG)

        self.content_inner.bind(
            "<Configure>",
            lambda e: canvas_scroll.configure(
                scrollregion=canvas_scroll.bbox("all")))

        canvas_scroll.create_window((0, 0), window=self.content_inner, anchor="nw")
        canvas_scroll.configure(yscrollcommand=scrollbar.set)
        canvas_scroll.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        def _on_mousewheel(event):
            canvas_scroll.yview_scroll(int(-1 * (event.delta / 120)), "units")
        canvas_scroll.bind_all("<MouseWheel>", _on_mousewheel)

        # Frames de cada aba
        for _ in tabs_info:
            f = tk.Frame(self.content_inner, bg=DARK_BG)
            self.tab_frames.append(f)

        # ── Switch de abas ───────────────────────────────────────────────
        def _switch_tab(idx):
            if self.current_tab_idx == idx:
                return
            if self.current_tab_idx != -1:
                old_name_lbl, old_sub_lbl, old_icon_lbl, old_bar, old_row, old_inner = self.tab_buttons[self.current_tab_idx]
                for w in [old_row, old_inner, old_icon_lbl, old_name_lbl, old_sub_lbl]:
                    w.configure(bg=SIDEBAR_BG)
                old_bar.configure(bg=SIDEBAR_BG)
                self.tab_frames[self.current_tab_idx].pack_forget()

            self.current_tab_idx = idx
            new_name_lbl, new_sub_lbl, new_icon_lbl, new_bar, new_row, new_inner = self.tab_buttons[idx]
            for w in [new_row, new_inner, new_icon_lbl, new_name_lbl, new_sub_lbl]:
                w.configure(bg="#1a1a38")
            new_bar.configure(bg=ACCENT)
            self.tab_frames[idx].pack(fill="both", expand=True)
            icon, name, sub = tabs_info[idx]
            self._cfg_title_lbl.configure(text=f"{icon}  {name}")
            self._cfg_sub_lbl.configure(text=sub)
            canvas_scroll.yview_moveto(0)

        # Cria botões da sidebar
        for i, (icon, name, sub) in enumerate(tabs_info):
            row = tk.Frame(sidebar, bg=SIDEBAR_BG, cursor="hand2")
            row.pack(fill="x", pady=1)

            bar = tk.Frame(row, bg=SIDEBAR_BG, width=4)
            bar.pack(side="left", fill="y")

            btn_inner = tk.Frame(row, bg=SIDEBAR_BG, padx=12, pady=10, cursor="hand2")
            btn_inner.pack(side="left", fill="x", expand=True)

            icon_lbl = tk.Label(btn_inner, text=icon, font=("Segoe UI", 13),
                                bg=SIDEBAR_BG, fg="#6666aa")
            icon_lbl.grid(row=0, column=0, rowspan=2, padx=(0, 10))

            name_lbl = tk.Label(btn_inner, text=name, font=("Segoe UI", 10, "bold"),
                                bg=SIDEBAR_BG, fg="#6666aa", anchor="w")
            name_lbl.grid(row=0, column=1, sticky="w")

            sub_lbl = tk.Label(btn_inner, text=sub, font=("Segoe UI", 8),
                               bg=SIDEBAR_BG, fg="#333366", anchor="w")
            sub_lbl.grid(row=1, column=1, sticky="w")

            all_widgets = [row, btn_inner, icon_lbl, name_lbl, sub_lbl]

            for w in all_widgets:
                w.bind("<Button-1>", lambda e, x=i: _switch_tab(x))
                w.bind("<Enter>",  lambda e, ws=all_widgets: [ww.configure(bg="#1a1a38") for ww in ws])
                w.bind("<Leave>",  lambda e, ws=all_widgets, idx2=i:
                       [ww.configure(bg="#1a1a38" if self.current_tab_idx == idx2 else SIDEBAR_BG)
                        for ww in ws])

            self.tab_buttons.append((name_lbl, sub_lbl, icon_lbl, bar, row, btn_inner))

        # Rodapé da sidebar
        tk.Frame(sidebar, bg="#1e1e40", height=1).pack(fill="x", padx=16, pady=8, side="bottom")
        tk.Label(sidebar, text="v1.1", font=("Segoe UI", 8),
                 fg="#333366", bg=SIDEBAR_BG).pack(side="bottom", pady=6)

        # ── Footer fixo ─────────────────────────────────────────────────
        footer = tk.Frame(right_side, bg=DARK_BG, padx=20, pady=14)
        footer.pack(fill="x", side="bottom")

        tk.Frame(footer, bg=C["border"], height=1).pack(fill="x", pady=(0, 12))

        footer_btns = tk.Frame(footer, bg=DARK_BG)
        footer_btns.pack(fill="x")

        save_btn = tk.Button(
            footer_btns,
            text="  ✓  Confirmar e Salvar  ",
            font=("Segoe UI", 11, "bold"),
            bg=ACCENT, fg="white",
            activebackground=C["accent_hover"], activeforeground="white",
            relief="flat", cursor="hand2", pady=11,
            command=self._confirm_devices
        )
        save_btn.pack(side="left", fill="x", expand=True)

        if self.config.get("input_device") is not None:
            back_btn = tk.Button(
                footer_btns,
                text="  ← Voltar  ",
                font=("Segoe UI", 10),
                bg=C["bg_input"], fg=C["text_primary"],
                activebackground=C["bg_hover"], activeforeground=C["text_primary"],
                relief="flat", cursor="hand2", pady=11,
                command=self._use_saved_config
            )
            back_btn.pack(side="left", padx=(10, 0))

        # ================================================================
        #  CONTEÚDO DAS ABAS
        # ================================================================

        # ── ABA 0 : ÁUDIO ────────────────────────────────────────────────
        af = self.tab_frames[0]

        card0a = tk.Frame(af, bg=CARD_BG, padx=20, pady=18)
        card0a.pack(fill="x", pady=(0, 12))

        make_section_label(card0a, "🎙️  Dispositivos de Áudio")

        make_field_label(card0a, "Microfone (Entrada)")
        input_devices = get_input_devices()
        self.input_device_map = {dev[1]: dev[0] for dev in input_devices}
        input_names = [dev[1] for dev in input_devices]
        self.input_var = tk.StringVar()
        saved_input = self.config.get("input_device_name", "")
        if saved_input in input_names: self.input_var.set(saved_input)
        elif input_names:              self.input_var.set(input_names[0])
        ttk.Combobox(card0a, textvariable=self.input_var,
                     values=input_names, state="readonly",
                     style="Dark.TCombobox").pack(fill="x", ipady=3)

        make_field_label(card0a, "Alto-falante (Saída)")
        output_devices = get_output_devices()
        self.output_device_map = {dev[1]: dev[0] for dev in output_devices}
        output_names = [dev[1] for dev in output_devices]
        self.output_var = tk.StringVar()
        saved_output = self.config.get("output_device_name", "")
        if saved_output in output_names: self.output_var.set(saved_output)
        elif output_names:               self.output_var.set(output_names[0])
        ttk.Combobox(card0a, textvariable=self.output_var,
                     values=output_names, state="readonly",
                     style="Dark.TCombobox").pack(fill="x", ipady=3)

        card0b = tk.Frame(af, bg=CARD_BG, padx=20, pady=18)
        card0b.pack(fill="x")

        make_section_label(card0b, "⚡  Dispositivo de Processamento")

        gpu_avail = has_cuda()
        self.device_proc_var = tk.StringVar(
            value=self.config.get("processing_device", "cpu"))

        proc_row = tk.Frame(card0b, bg=CARD_BG)
        proc_row.pack(fill="x")
        make_radio(proc_row, "  CPU  (Universal)", self.device_proc_var, "cpu")
        if gpu_avail:
            gpu_name = get_gpu_name() or "Detectada"
            make_radio(proc_row, f"  GPU  (CUDA: {gpu_name})",
                       self.device_proc_var, "cuda", color=C["success"])
            chip = tk.Frame(card0b, bg="#0a2a18", padx=10, pady=5)
            chip.pack(anchor="w", fill="x", pady=(4, 0))
            tk.Label(chip, text=f"✅  GPU CUDA disponível: {gpu_name}",
                     font=("Segoe UI", 9, "bold"),
                     fg=C["success"], bg="#0a2a18").pack(side="left")
        else:
            chip = tk.Frame(card0b, bg="#1a1a2e", padx=10, pady=5)
            chip.pack(anchor="w", fill="x", pady=(4, 0))
            tk.Label(chip, text="ℹ️  GPU CUDA não detectada (usando CPU)",
                     font=("Segoe UI", 9),
                     fg=C["text_muted"], bg="#1a1a2e").pack(side="left")

        # ── ABA 1 : INTELIGÊNCIA ────────────────────────────────────────
        bf = self.tab_frames[1]

        card1a = tk.Frame(bf, bg=CARD_BG, padx=20, pady=18)
        card1a.pack(fill="x", pady=(0, 12))

        make_section_label(card1a, "🧠  Backend LLM")

        self.llm_backend_var = tk.StringVar(
            value=self.config.get("llm_backend", "lmstudio"))

        for b_name, b_val, b_tag in [
            ("LM Studio",  "lmstudio",  "Local · porta 1234"),
            ("Ollama",     "ollama",    "Local · porta 11434"),
            ("OpenRouter", "openrouter","Nuvem · chave de API"),
        ]:
            row_b = tk.Frame(card1a, bg=CARD_BG, pady=4)
            row_b.pack(fill="x")
            tk.Radiobutton(row_b, text=f"  {b_name}",
                           variable=self.llm_backend_var, value=b_val,
                           font=("Segoe UI", 10, "bold"),
                           fg=C["text_primary"], bg=CARD_BG,
                           selectcolor=C["bg_input"],
                           activebackground=CARD_BG, cursor="hand2").pack(side="left")
            tk.Label(row_b, text=b_tag, font=("Segoe UI", 9),
                     fg=C["text_muted"], bg=CARD_BG).pack(side="left", padx=6)

        # Painel OpenRouter
        self.or_settings_frame = tk.Frame(card1a, bg="#0d0d22", padx=14, pady=10)

        tk.Label(self.or_settings_frame, text="Chave de API",
                 font=("Segoe UI", 9), fg=C["text_secondary"],
                 bg="#0d0d22").pack(anchor="w")

        k_row = tk.Frame(self.or_settings_frame, bg="#0d0d22")
        k_row.pack(fill="x", pady=(2, 8))
        self.or_key_var = tk.StringVar(
            value=self.config.get("openrouter_selected_key_name", ""))
        self.or_key_selector = ttk.Combobox(
            k_row, textvariable=self.or_key_var,
            values=list(self.config.get("openrouter_keys", {}).keys()),
            state="readonly", style="Dark.TCombobox")
        self.or_key_selector.pack(side="left", fill="x", expand=True, ipady=3)
        tk.Button(k_row, text=" ＋ ", bg=ACCENT, fg="white", relief="flat",
                  font=("Segoe UI", 10, "bold"),
                  command=self._manage_openrouter_keys).pack(side="left", padx=(6, 0))

        tk.Label(self.or_settings_frame, text="Modelo ID",
                 font=("Segoe UI", 9), fg=C["text_secondary"],
                 bg="#0d0d22").pack(anchor="w")
        self.or_model_var = tk.StringVar(
            value=self.config.get("openrouter_model", "google/gemini-2.0-flash-001"))
        tk.Entry(self.or_settings_frame, textvariable=self.or_model_var,
                 bg=C["bg_input"], fg="white", relief="flat",
                 insertbackground="white", font=("Segoe UI", 10),
                 highlightthickness=1, highlightbackground=C["border"],
                 highlightcolor=ACCENT).pack(fill="x", ipady=4)

        def _toggle_or(*args):
            if self.llm_backend_var.get() == "openrouter":
                self.or_settings_frame.pack(fill="x", pady=(8, 0))
            else:
                self.or_settings_frame.pack_forget()
        self.llm_backend_var.trace_add("write", _toggle_or)
        _toggle_or()

        card1b = tk.Frame(bf, bg=CARD_BG, padx=20, pady=18)
        card1b.pack(fill="x")
        make_section_label(card1b, "🔍  Detecção de Modelo")

        det_row = tk.Frame(card1b, bg=CARD_BG)
        det_row.pack(fill="x")

        self.llm_model_label = tk.Label(
            det_row, text="● Aguardando detecção",
            font=("Segoe UI", 10), fg=C["text_muted"], bg=CARD_BG)
        self.llm_model_label.pack(side="left")

        def _det():
            self.llm_model_label.configure(text="⏳ Detectando...", fg=C["warning"])
            self.config["llm_backend"] = self.llm_backend_var.get()
            save_config(self.config)
            def _run():
                m = detect_llm_model()
                color = C["success"] if not m.startswith("Erro") else C["danger"]
                icon  = "✅" if not m.startswith("Erro") else "❌"
                self.llm_model_label.configure(text=f"{icon}  {m}", fg=color)
            threading.Thread(target=_run, daemon=True).start()

        tk.Button(det_row, text="  Detectar  ",
                  bg=C["bg_input"], fg="white", relief="flat",
                  font=("Segoe UI", 9), padx=10, cursor="hand2",
                  activebackground=C["bg_hover"],
                  command=_det).pack(side="right")

        # ── ABA 2 : VOZ (TTS) ───────────────────────────────────────────
        vf = self.tab_frames[2]

        card2a = tk.Frame(vf, bg=CARD_BG, padx=20, pady=18)
        card2a.pack(fill="x", pady=(0, 12))

        make_section_label(card2a, "🗣️  Configuração de Voz")

        self.tts_var = tk.BooleanVar(value=self.config.get("tts_enabled", False))
        make_check(card2a, "  Ativar fala da Nila",
                   self.tts_var, color=ACCENT, fontsize=11)

        make_divider(card2a)
        tk.Label(card2a, text="Motor de Síntese de Voz",
                 font=("Segoe UI", 10, "bold"),
                 fg=C["text_primary"], bg=CARD_BG).pack(anchor="w", pady=(0, 6))

        self.tts_backend_var = tk.StringVar(
            value=self.config.get("tts_backend", "omnivoice"))

        for t_name, t_val, t_note in [
            ("OmniVoice", "omnivoice", "Alta qualidade · CUDA recomendado"),
            ("Kokoro TTS","kokoro",    "Rápido · leve"),
            ("Sistema",   "pyttsx3",  "Voz padrão do Windows"),
        ]:
            row_t = tk.Frame(card2a, bg=CARD_BG, pady=3)
            row_t.pack(fill="x")
            tk.Radiobutton(row_t, text=f"  {t_name}",
                           variable=self.tts_backend_var, value=t_val,
                           font=("Segoe UI", 10, "bold"),
                           fg=C["text_primary"], bg=CARD_BG,
                           selectcolor=C["bg_input"],
                           activebackground=CARD_BG, cursor="hand2").pack(side="left")
            tk.Label(row_t, text=t_note, font=("Segoe UI", 9),
                     fg=C["text_muted"], bg=CARD_BG).pack(side="left", padx=6)

        make_divider(card2a)
        self.tts_render_all_var = tk.BooleanVar(
            value=self.config.get("tts_render_all", False))
        make_check(card2a,
                   "  Modo Fluido  (gera o áudio completo antes de falar)",
                   self.tts_render_all_var, color=C["text_secondary"], fontsize=9)

        # Painel Kokoro (status)
        self.kokoro_frame = tk.Frame(vf, bg="#1a1200", padx=16, pady=10)
        self.lbl_kokoro_status = tk.Label(
            self.kokoro_frame, text="", font=("Segoe UI", 9), bg="#1a1200")
        self.btn_download_kokoro = tk.Button(
            self.kokoro_frame,
            text="  ⬇  Instalar Kokoro TTS  ",
            bg=C["warning"], fg="#111", relief="flat", cursor="hand2",
            font=("Segoe UI", 9, "bold"),
            command=self._install_kokoro)

        def _up_k(*args):
            if self.tts_backend_var.get() == "kokoro":
                self.kokoro_frame.pack(fill="x", pady=(0, 12))
                try:
                    import kokoro  # noqa
                    self.lbl_kokoro_status.configure(
                        text="✅  Kokoro instalado e pronto",
                        fg=C["success"])
                    self.lbl_kokoro_status.pack(side="left")
                    self.btn_download_kokoro.pack_forget()
                except ImportError:
                    self.lbl_kokoro_status.pack_forget()
                    self.btn_download_kokoro.pack(side="left")
            else:
                self.kokoro_frame.pack_forget()
        self.tts_backend_var.trace_add("write", _up_k)
        _up_k()

        # ── ABA 3 : TRANSCRIÇÃO ─────────────────────────────────────────
        tf = self.tab_frames[3]

        card3 = tk.Frame(tf, bg=CARD_BG, padx=20, pady=18)
        card3.pack(fill="x")

        make_section_label(card3, "📝  Modelo Whisper")

        tk.Label(card3,
                 text="Modelos maiores são mais precisos, mas exigem mais GPU / RAM.",
                 font=("Segoe UI", 9), fg=C["text_muted"], bg=CARD_BG,
                 wraplength=560, justify="left").pack(anchor="w", pady=(0, 10))

        self.model_var = tk.StringVar(
            value=self.config.get("whisper_model", WHISPER_MODEL))

        models_data = [
            ("tiny",   "Tiny",   "Muito rápido · menor precisão",  C["text_muted"]),
            ("base",   "Base",   "Equilibrado  · recomendado",     C["success"]),
            ("small",  "Small",  "Preciso      · ~500 MB VRAM",   C["text_primary"]),
            ("medium", "Medium", "Alta precisão · ~1.5 GB VRAM",  C["warning"]),
            ("large",  "Large",  "Máxima precisão · ~3 GB VRAM",  C["danger"]),
        ]

        for m_val, m_name, m_note, m_col in models_data:
            row_m = tk.Frame(card3, bg=CARD_BG, pady=4)
            row_m.pack(fill="x")
            tk.Radiobutton(row_m, text=f"  {m_name}",
                           variable=self.model_var, value=m_val,
                           font=("Segoe UI", 10, "bold"),
                           fg=m_col, bg=CARD_BG,
                           selectcolor=C["bg_input"],
                           activebackground=CARD_BG, cursor="hand2").pack(side="left")
            tk.Label(row_m, text=m_note, font=("Segoe UI", 9),
                     fg=C["text_muted"], bg=CARD_BG).pack(side="left", padx=8)

        # ── ABA 4 : SPOTIFY ─────────────────────────────────────────────
        sf = self.tab_frames[4]

        card4 = tk.Frame(sf, bg=CARD_BG, padx=20, pady=18)
        card4.pack(fill="x")

        make_section_label(card4, "🎵  Spotify Developer App")

        tk.Label(card4,
                 text="Crie um App em  developer.spotify.com  e copie as credenciais abaixo.",
                 font=("Segoe UI", 9), fg=C["text_muted"], bg=CARD_BG,
                 wraplength=560, justify="left").pack(anchor="w", pady=(0, 12))

        make_field_label(card4, "Client ID")
        self.sp_id_var = tk.StringVar(
            value=self.config.get("spotify_client_id", ""))
        make_entry(card4, self.sp_id_var)

        make_field_label(card4, "Client Secret")
        self.sp_secret_var = tk.StringVar(
            value=self.config.get("spotify_client_secret", ""))
        make_entry(card4, self.sp_secret_var, show="●")

        make_divider(card4)

        spotify_connected = (
            self.config.get("spotify_client_id") and
            os.path.exists(os.path.join(
                os.path.dirname(os.path.abspath(__file__)), ".spotify_cache"))
        )
        status_badge_bg = "#0a2a18" if spotify_connected else "#1a1a2e"
        status_badge = tk.Frame(card4, bg=status_badge_bg, padx=12, pady=6)
        status_badge.pack(fill="x", pady=(0, 10))
        status_icon = "✅" if spotify_connected else "○"
        status_text = "Conectado (cache presente)" if spotify_connected else "Não conectado"
        status_col  = C["success"] if spotify_connected else C["text_muted"]
        self.sp_status_label = tk.Label(
            status_badge,
            text=f"{status_icon}  {status_text}",
            font=("Segoe UI", 9, "bold"), fg=status_col, bg=status_badge_bg)
        self.sp_status_label.pack(side="left")

        self.sp_auth_btn = tk.Button(
            card4,
            text="  🎵  Conectar com Spotify  ",
            font=("Segoe UI", 10, "bold"),
            bg="#1DB954", fg="white", activebackground="#17a349",
            relief="flat", cursor="hand2", pady=10,
            command=self._auth_spotify)
        self.sp_auth_btn.pack(fill="x")

        # ── ABA 5 : DISCORD ─────────────────────────────────────────────
        df = self.tab_frames[5]

        card5 = tk.Frame(df, bg=CARD_BG, padx=20, pady=18)
        card5.pack(fill="x")

        make_section_label(card5, "🎮  Discord Bot")

        tk.Label(card5,
                 text="Crie um Bot em  discord.com/developers  e cole o Token abaixo.",
                 font=("Segoe UI", 9), fg=C["text_muted"], bg=CARD_BG,
                 wraplength=560, justify="left").pack(anchor="w", pady=(0, 12))

        make_field_label(card5, "Bot Token")
        self.discord_token_var = tk.StringVar(
            value=self.config.get("discord_bot_token", ""))
        make_entry(card5, self.discord_token_var, show="●")

        info_chip = tk.Frame(card5, bg="#0d0d22", padx=12, pady=8)
        info_chip.pack(fill="x", pady=(12, 0))
        tk.Label(info_chip,
                 text="💡  O botão para ligar a Nila no Discord fica na tela principal.",
                 font=("Segoe UI", 9, "italic"),
                 fg="#6666cc", bg="#0d0d22").pack(side="left")

        self.discord_status_label = tk.Label(
            df, text="", font=("Segoe UI", 9),
            fg=C["text_muted"], bg=DARK_BG)
        self.discord_status_label.pack(anchor="w", padx=20)

        # ── ABA 6 : WHATSAPP ────────────────────────────────────────────
        wf = self.tab_frames[6]

        card6 = tk.Frame(wf, bg=CARD_BG, padx=20, pady=18)
        card6.pack(fill="x", pady=(0, 12))

        make_section_label(card6, "💬  WhatsApp — Gerenciar Conta")

        tk.Label(card6,
                 text="A Nila salva a sessão do WhatsApp localmente para não precisar "
                      "escanear o QR Code toda vez. Use as opções abaixo para trocar de "
                      "conta ou forçar uma nova autenticação.",
                 font=("Segoe UI", 9), fg=C["text_muted"], bg=CARD_BG,
                 wraplength=560, justify="left").pack(anchor="w", pady=(0, 14))

        # Status da sessão
        wa_session_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "whatsapp_session")
        wa_has_session = os.path.exists(wa_session_dir) and bool(os.listdir(wa_session_dir))

        badge_bg  = "#0a2a18" if wa_has_session else "#1a1a2e"
        wa_badge  = tk.Frame(card6, bg=badge_bg, padx=14, pady=8)
        wa_badge.pack(fill="x", pady=(0, 16))

        status_icon = "✅" if wa_has_session else "○"
        status_txt  = "Sessão ativa salva" if wa_has_session else "Nenhuma sessão salva"
        status_col  = C["success"] if wa_has_session else C["text_muted"]
        self.wa_status_lbl = tk.Label(
            wa_badge, text=f"{status_icon}  {status_txt}",
            font=("Segoe UI", 9, "bold"), fg=status_col, bg=badge_bg)
        self.wa_status_lbl.pack(side="left")

        # Status do Bot (Rodando ou não)
        self.wa_bot_status_lbl = tk.Label(
            wa_badge, text="• OFFLINE",
            font=("Segoe UI", 9, "bold"), fg=C["text_muted"], bg=badge_bg)
        self.wa_bot_status_lbl.pack(side="right")

        # Caminho da sessão
        path_frame = tk.Frame(card6, bg="#0d0d22", padx=12, pady=8)
        path_frame.pack(fill="x", pady=(0, 16))
        tk.Label(path_frame, text="📁  Pasta da sessão:",
                 font=("Segoe UI", 9, "bold"),
                 fg=C["text_secondary"], bg="#0d0d22").pack(anchor="w")
        tk.Label(path_frame, text=wa_session_dir,
                 font=("Segoe UI", 8),
                 fg="#6666cc", bg="#0d0d22", wraplength=500).pack(anchor="w", pady=(2, 0))

        make_divider(card6)

        # Botão Trocar Conta
        def _wa_change_account():
            """Para o bot, apaga a sessão e reinicia (mostrará QR Code)."""
            import shutil
            # Para o bot se estiver rodando
            was_running = getattr(self, 'whatsapp_running', False)
            if was_running:
                self._stop_whatsapp()

            # Apaga a sessão
            try:
                if os.path.exists(wa_session_dir):
                    shutil.rmtree(wa_session_dir)
                    os.makedirs(wa_session_dir, exist_ok=True)
                self.wa_status_lbl.configure(
                    text="○  Sessão removida — pronto para nova conta",
                    fg=C["warning"],
                    bg="#1a1200")
                wa_badge.configure(bg="#1a1200")
                self.wa_change_btn.configure(
                    text="  ✓  Sessão apagada!",
                    bg=C["success"], state="disabled")
                self.root.after(3000, lambda: self.wa_change_btn.configure(
                    text="  🔄  Trocar Conta do WhatsApp  ",
                    bg="#25D366", state="normal"))
                self._chat_system_msg(
                    "Sessão do WhatsApp removida! "
                    "Ative o WhatsApp na tela principal para escanear o QR Code com a nova conta.")
            except Exception as e:
                messagebox.showerror("Erro", f"Não foi possível apagar a sessão:\n{e}")

            # Reinicia o bot automaticamente se estava rodando
            if was_running:
                self._start_whatsapp()

        self.wa_change_btn = tk.Button(
            card6,
            text="  🔄  Trocar Conta do WhatsApp  ",
            font=("Segoe UI", 10, "bold"),
            bg="#25D366", fg="white",
            activebackground="#1eab52", activeforeground="white",
            relief="flat", cursor="hand2", pady=12,
            command=_wa_change_account)
        self.wa_change_btn.pack(fill="x", pady=(0, 10))

        # Botão de Ligar/Desligar Bot na Aba
        self.wa_tab_toggle_btn = tk.Button(
            card6,
            text="  🚀  Ligar Bot do WhatsApp  ",
            font=("Segoe UI", 10, "bold"),
            bg=C["accent"], fg="white",
            activebackground=C["accent_hover"], activeforeground="white",
            relief="flat", cursor="hand2", pady=12,
            command=self._toggle_whatsapp)
        self.wa_tab_toggle_btn.pack(fill="x", pady=(0, 10))

        # Botão apenas apagar sessão (sem reiniciar bot)
        def _wa_clear_session_only():
            import shutil
            if not messagebox.askyesno(
                    "Apagar sessão",
                    "Isso vai desconectar o WhatsApp.\nContinuar?"):
                return
            try:
                if os.path.exists(wa_session_dir):
                    shutil.rmtree(wa_session_dir)
                    os.makedirs(wa_session_dir, exist_ok=True)
                self.wa_status_lbl.configure(
                    text="○  Sessão removida",
                    fg=C["text_muted"],
                    bg="#1a1a2e")
                wa_badge.configure(bg="#1a1a2e")
                self._chat_system_msg("Sessão do WhatsApp apagada.")
            except Exception as e:
                messagebox.showerror("Erro", f"Erro ao apagar sessão:\n{e}")

        tk.Button(
            card6,
            text="  🗑️  Apenas apagar sessão (sem reiniciar)  ",
            font=("Segoe UI", 9),
            bg=C["bg_input"], fg=C["text_secondary"],
            activebackground=C["bg_hover"],
            relief="flat", cursor="hand2", pady=8,
            command=_wa_clear_session_only).pack(fill="x")

        make_divider(card6)

        make_section_label(card6, "🎙️  Respostas por Áudio")

        tk.Label(card6,
                 text="Escolha se a Nila deve responder por áudio ou texto por padrão no WhatsApp.",
                 font=("Segoe UI", 9), fg=C["text_muted"], bg=CARD_BG,
                 wraplength=560, justify="left").pack(anchor="w", pady=(0, 10))

        self.wa_audio_var = tk.BooleanVar(value=self.config.get("whatsapp_audio", False))
        make_check(card6, "Enviar respostas em áudio por padrão", self.wa_audio_var)

        # Dica
        hint = tk.Frame(wf, bg="#0d0d22", padx=14, pady=10)
        hint.pack(fill="x", pady=(12, 0))
        tk.Label(
            hint,
            text="💡  Após trocar a conta, ative o WhatsApp na tela principal. "
                 "Um QR Code vai aparecer no navegador para autenticar a nova conta.",
            font=("Segoe UI", 9, "italic"),
            fg="#6666cc", bg="#0d0d22",
            wraplength=550, justify="left").pack(anchor="w")

        # ── ABA 7 : AVANÇADO ───────────────────────────────────────────
        af = self.tab_frames[7]

        card7 = tk.Frame(af, bg=CARD_BG, padx=20, pady=18)
        card7.pack(fill="x", pady=(0, 12))

        make_section_label(card7, "🛠️  Ferramentas de Depuração")

        tk.Label(card7,
                 text="Use o console abaixo para visualizar logs em tempo real dos bots "
                      "e identificar possíveis erros de conexão ou processamento.",
                 font=("Segoe UI", 9), fg=C["text_muted"], bg=CARD_BG,
                 wraplength=560, justify="left").pack(anchor="w", pady=(0, 16))

        self.log_btn = tk.Button(
            card7,
            text="  🖥️  Abrir Visualizador de Logs  ",
            font=("Segoe UI", 10, "bold"),
            bg="#3a3a5a", fg="white",
            activebackground="#4a4a6a", activeforeground="white",
            relief="flat", cursor="hand2", pady=12,
            command=self._open_log_window)
        self.log_btn.pack(fill="x", pady=(0, 10))

        make_divider(card7)

        make_section_label(card7, "⚙️  Desenvolvedor")
        self.debug_mode_var = tk.BooleanVar(value=self.config.get("debug_mode", False))
        make_check(card7, "Habilitar logs detalhados no terminal", self.debug_mode_var)

        # ── Ativa primeira aba ───────────────────────────────────────────
        _switch_tab(0)

    def _install_kokoro(self):
        self.btn_download_kokoro.configure(text="Instalando kokoro... aguarde", state="disabled", bg=COLORS["text_muted"])
        self.root.update()
        
        def _installer():
            import subprocess
            import sys
            try:
                # Instala a biblioteca do kokoro pip package e soundfile
                subprocess.check_call([sys.executable, "-m", "pip", "install", "kokoro", "soundfile"])
                # Pós Instalação bem sucedida
                self.root.after(0, lambda: self.btn_download_kokoro.configure(
                    text="Download concluído!", bg=COLORS["success"]))
                self.root.after(2000, lambda: self.tts_backend_var.set("kokoro"))
            except Exception as e:
                self.root.after(0, lambda: self.btn_download_kokoro.configure(
                    text="Falha no Download. Tentar novamente", bg=COLORS["danger"], state="normal"))
        
        threading.Thread(target=_installer, daemon=True).start()

    def _manage_openrouter_keys(self):
        """Abre janela para gerenciar chaves do OpenRouter."""
        manager = tk.Toplevel(self.root)
        manager.title("Gerenciar Chaves OpenRouter")
        manager.geometry("450x500")
        manager.configure(bg=COLORS["bg_dark"])
        manager.transient(self.root)
        manager.grab_set()
        
        # Faz o centro da tela
        manager.update_idletasks()
        w = manager.winfo_width()
        h = manager.winfo_height()
        extra_w = (manager.winfo_screenwidth() - w) // 2
        extra_h = (manager.winfo_screenheight() - h) // 2
        manager.geometry(f"+{extra_w}+{extra_h}")

        content = tk.Frame(manager, bg=COLORS["bg_dark"], padx=20, pady=20)
        content.pack(fill="both", expand=True)

        tk.Label(content, text="Gerenciar Chaves", font=("Segoe UI", 14, "bold"),
                 fg=COLORS["accent"], bg=COLORS["bg_dark"]).pack(anchor="w", pady=(0, 10))

        # Lista de chaves atuais
        list_frame = tk.Frame(content, bg=COLORS["bg_card"], padx=10, pady=10)
        list_frame.pack(fill="both", expand=True, pady=(0, 20))

        tk.Label(list_frame, text="Chaves Salvas:", font=("Segoe UI", 10, "bold"),
                 fg=COLORS["text_primary"], bg=COLORS["bg_card"]).pack(anchor="w", pady=(0, 5))

        list_box = tk.Listbox(list_frame, bg=COLORS["bg_input"], fg=COLORS["text_primary"],
                              font=("Segoe UI", 10), relief="flat", highlightthickness=0)
        list_box.pack(fill="both", expand=True)

        def _refresh_list():
            list_box.delete(0, tk.END)
            keys = self.config.get("openrouter_keys", {})
            for name in keys:
                list_box.insert(tk.END, name)

        _refresh_list()

        # Inputs para nova chave
        add_frame = tk.Frame(content, bg=COLORS["bg_dark"])
        add_frame.pack(fill="x")

        tk.Label(add_frame, text="Nome da Chave (ex: Pessoal):", font=("Segoe UI", 9),
                 fg=COLORS["text_muted"], bg=COLORS["bg_dark"]).pack(anchor="w")
        name_var = tk.StringVar()
        tk.Entry(add_frame, textvariable=name_var, font=("Segoe UI", 10),
                 bg=COLORS["bg_input"], fg=COLORS["text_primary"], relief="flat", insertbackground="white").pack(fill="x", pady=(2, 8), ipady=2)

        tk.Label(add_frame, text="Chave de API:", font=("Segoe UI", 9),
                 fg=COLORS["text_muted"], bg=COLORS["bg_dark"]).pack(anchor="w")
        val_var = tk.StringVar()
        tk.Entry(add_frame, textvariable=val_var, font=("Segoe UI", 10),
                 bg=COLORS["bg_input"], fg=COLORS["text_primary"], relief="flat", insertbackground="white").pack(fill="x", pady=(2, 12), ipady=2)

        def _add_key():
            name = name_var.get().strip()
            val = val_var.get().strip()
            if not name or not val:
                messagebox.showwarning("Aviso", "Preencha nome e chave!")
                return
            
            if "openrouter_keys" not in self.config:
                self.config["openrouter_keys"] = {}
            
            self.config["openrouter_keys"][name] = val
            save_config(self.config)
            _refresh_list()
            name_var.set("")
            val_var.set("")
            
            # Atualiza o combobox na tela principal
            self.or_key_selector["values"] = list(self.config["openrouter_keys"].keys())
            if not self.or_key_var.get():
                self.or_key_var.set(name)

        def _remove_key():
            sel = list_box.curselection()
            if not sel: return
            name = list_box.get(sel[0])
            if messagebox.askyesno("Confirmar", f"Excluir a chave '{name}'?"):
                del self.config["openrouter_keys"][name]
                save_config(self.config)
                _refresh_list()
                self.or_key_selector["values"] = list(self.config["openrouter_keys"].keys())
                if self.or_key_var.get() == name:
                    self.or_key_var.set("")

        btn_row = tk.Frame(content, bg=COLORS["bg_dark"])
        btn_row.pack(fill="x", pady=(10, 0))

        tk.Button(btn_row, text=" Adicionar Chave ", font=("Segoe UI", 9, "bold"),
                  bg=COLORS["accent"], fg="white", relief="flat", cursor="hand2", padx=10, pady=5,
                  command=_add_key).pack(side="left", padx=(0, 5))

        tk.Button(btn_row, text=" Remover Selecionada ", font=("Segoe UI", 9),
                  bg=COLORS["danger"], fg="white", relief="flat", cursor="hand2", padx=10, pady=5,
                  command=_remove_key).pack(side="left")

        tk.Button(content, text=" Fechar ", font=("Segoe UI", 10, "bold"),
                  bg=COLORS["bg_input"], fg=COLORS["text_secondary"], relief="flat", cursor="hand2", pady=8,
                  command=manager.destroy).pack(fill="x", pady=(20, 0))

    def _confirm_devices(self):
        input_name = self.input_var.get()
        output_name = self.output_var.get()

        if not input_name:
            messagebox.showwarning("Aviso", "Selecione um dispositivo de entrada!")
            return

        input_id = self.input_device_map.get(input_name)
        output_id = self.output_device_map.get(output_name)

        # Salva config
        self.config["input_device"] = input_id
        self.config["input_device_name"] = input_name
        self.config["output_device"] = output_id
        self.config["output_device_name"] = output_name
        self.config["whisper_model"] = self.model_var.get()
        self.config["processing_device"] = self.device_proc_var.get()
        self.config["llm_backend"] = self.llm_backend_var.get()
        self.config["openrouter_selected_key_name"] = self.or_key_var.get()
        self.config["openrouter_model"] = self.or_model_var.get()
        self.config["tts_enabled"] = self.tts_var.get()
        self.config["tts_backend"] = self.tts_backend_var.get()
        self.config["tts_render_all"] = self.tts_render_all_var.get()
        self.config["debug_mode"] = self.debug_mode_var.get()
        
        # Spotify Config
        self.config["spotify_client_id"] = self.sp_id_var.get()
        self.config["spotify_client_secret"] = self.sp_secret_var.get()
        self.config["spotify_redirect_uri"] = "http://127.0.0.1:9090"
        
        # Discord Config
        self.config["discord_bot_token"] = self.discord_token_var.get()
        
        # WhatsApp Config
        self.config["whatsapp_audio"] = self.wa_audio_var.get()
        self.whatsapp_audio_enabled = self.wa_audio_var.get()
        
        # Sincroniza botao da tela principal se existir e for valido
        if hasattr(self, 'wa_audio_btn') and self.wa_audio_btn.winfo_exists():
            if self.whatsapp_audio_enabled:
                self.wa_audio_btn.configure(text="  WA Audio: ON  ", bg="#e67e22", fg="white")
            else:
                self.wa_audio_btn.configure(text="  WA Áudio  ", bg=COLORS["bg_input"], fg=COLORS["text_secondary"])
        
        self.tts_enabled = self.tts_var.get()
        save_config(self.config)

        # Inicializa ou desliga o TTS conforme configuracao
        if self.tts_enabled:
            try:
                from nila_tts import init_tts
                init_tts()
            except Exception as e:
                print(f"[NILA] Erro ao iniciar TTS: {e}")
                self.tts_enabled = False
        else:
            try:
                from nila_tts import shutdown_tts
                shutdown_tts()
            except Exception:
                pass

        # Configura dispositivos
        sd.default.device = (input_id, output_id)

        self._show_main_screen()

    # ---- TELA PRINCIPAL (PREMIUM) ----
    def _show_main_screen(self):
        self._clear_window()
        self.root.geometry("960x780")
        self.root.minsize(780, 650)

        C = COLORS

        main = tk.Frame(self.root, bg=C["bg_dark"])
        main.pack(fill="both", expand=True)

        # ================================================================
        #  HEADER PREMIUM
        # ================================================================
        header = tk.Frame(main, bg="#13132b", padx=16, pady=0)
        header.pack(fill="x")

        # Camada superior do header: logo + toggles
        header_top = tk.Frame(header, bg="#13132b", pady=10)
        header_top.pack(fill="x")

        # ---- Lado esquerdo: logo ----
        logo_group = tk.Frame(header_top, bg="#13132b")
        logo_group.pack(side="left")

        logo_c = tk.Canvas(logo_group, width=36, height=36,
                           bg="#13132b", highlightthickness=0)
        logo_c.pack(side="left", padx=(0, 10))
        logo_c.create_oval(2, 2, 34, 34, fill=C["accent"], outline="")
        logo_c.create_text(18, 18, text="N", fill="white",
                           font=("Segoe UI", 15, "bold"))

        title_col = tk.Frame(logo_group, bg="#13132b")
        title_col.pack(side="left")

        tk.Label(title_col, text="NILA",
                 font=("Segoe UI", 16, "bold"),
                 fg="white", bg="#13132b").pack(side="left")

        # Status dot
        self.status_dot = tk.Canvas(title_col, width=10, height=10,
                                     bg="#13132b", highlightthickness=0)
        self.status_dot.pack(side="left", padx=(8, 0), pady=1)
        self.status_dot.create_oval(1, 1, 9, 9, fill=C["warning"], outline="")

        self.status_label = tk.Label(logo_group, text="Carregando modelo...",
                                     font=("Segoe UI", 9),
                                     fg=C["warning"], bg="#13132b")
        self.status_label.pack(side="left", padx=(12, 0), pady=(1, 0))

        # ---- Lado direito: botões utilitários ----
        util_group = tk.Frame(header_top, bg="#13132b")
        util_group.pack(side="right")

        # Config button
        btn_config = tk.Button(util_group, text=" ⚙ ",
                               font=("Segoe UI", 11),
                               bg="#1a1a38", fg=C["text_muted"],
                               activebackground=C["bg_hover"],
                               activeforeground=C["text_primary"],
                               relief="flat", cursor="hand2",
                               padx=6, pady=2,
                               command=self._show_device_screen)
        btn_config.pack(side="left", padx=2)

        # Pin button
        self.top_btn = tk.Button(util_group, text=" 📌 ",
                                 font=("Segoe UI", 10),
                                 bg="#1a1a38", fg=C["text_muted"],
                                 activebackground=C["bg_hover"],
                                 relief="flat", cursor="hand2",
                                 padx=6, pady=2,
                                 command=self._toggle_always_on_top)
        self.top_btn.pack(side="left", padx=2)

        # ── Barra de toggles (segunda linha do header) ──────────────────
        toggle_bar = tk.Frame(header, bg="#13132b", pady=6)
        toggle_bar.pack(fill="x")

        def make_toggle_btn(parent, text, is_on, on_color, command):
            bg = on_color if is_on else "#1a1a38"
            fg = "white" if is_on else C["text_muted"]
            btn = tk.Button(parent, text=text,
                            font=("Segoe UI", 8, "bold"),
                            bg=bg, fg=fg,
                            activebackground=C["bg_hover"],
                            activeforeground="white",
                            relief="flat", cursor="hand2",
                            padx=10, pady=4, bd=0,
                            command=command)
            btn.pack(side="left", padx=(0, 6))
            return btn

        self.whatsapp_btn = make_toggle_btn(
            toggle_bar,
            "  WhatsApp: ON  " if self.whatsapp_running else "  WhatsApp  ",
            self.whatsapp_running, C["success"], self._toggle_whatsapp)

        self.discord_btn = make_toggle_btn(
            toggle_bar,
            "  Discord: ON  " if self.discord_running else "  Discord  ",
            self.discord_running, "#5865F2", self._toggle_discord)

        wa_audio = self.whatsapp_audio_enabled
        self.wa_audio_btn = make_toggle_btn(
            toggle_bar,
            "  WA Audio: ON  " if wa_audio else "  WA Áudio  ",
            wa_audio, "#e67e22", self._toggle_wa_audio)

        self.tts_btn = make_toggle_btn(
            toggle_bar,
            "  Voz: ON  " if self.tts_enabled else "  Voz  ",
            self.tts_enabled, C["accent"], self._toggle_tts)

        self.notes_btn = tk.Button(toggle_bar, text="  📝 Notas  ",
                               font=("Segoe UI", 8, "bold"),
                               bg="#3a3520", fg="#fdd835",
                               activebackground="#4a4530",
                               activeforeground="#fdd835",
                               relief="flat", cursor="hand2",
                               padx=10, pady=4,
                               command=self._show_notes_menu)
        self.notes_btn.pack(side="left", padx=(0, 6))

        # Mic info no lado direito do toggle bar
        mic_name = self.config.get('input_device_name', 'N/A')
        if len(mic_name) > 40:
            mic_name = mic_name[:37] + "..."

        self.device_info_label = tk.Label(
            toggle_bar,
            text=f"🎙 {mic_name}",
            font=("Segoe UI", 8),
            fg="#444466", bg="#13132b")
        self.device_info_label.pack(side="right")

        # Linha fina separadora abaixo do header
        header_sep = tk.Frame(main, bg=C["accent"], height=2)
        header_sep.pack(fill="x")

        # ================================================================
        #  ÁREA DE CHAT
        # ================================================================
        chat_container = tk.Frame(main, bg=C["bg_dark"])

        # Sub-header com título "Conversa" + botões
        chat_header = tk.Frame(chat_container, bg=C["bg_dark"], padx=20, pady=8)
        chat_header.pack(fill="x")

        tk.Label(chat_header, text="💬  Conversa",
                 font=("Segoe UI", 11, "bold"),
                 fg=C["text_primary"], bg=C["bg_dark"]).pack(side="left")

        # Botão limpar
        btn_clear = tk.Button(chat_header, text="  🗑 Limpar  ",
                              font=("Segoe UI", 8),
                              bg="#1a1a38", fg=C["text_muted"],
                              activebackground=C["bg_hover"],
                              activeforeground=C["text_primary"],
                              relief="flat", cursor="hand2",
                              padx=6, pady=2,
                              command=self._clear_transcriptions)
        btn_clear.pack(side="right")

        # Botão salvar
        btn_save = tk.Button(chat_header, text="  💾 Salvar  ",
                             font=("Segoe UI", 8),
                             bg="#1a1a38", fg=C["text_muted"],
                             activebackground=C["bg_hover"],
                             activeforeground=C["text_primary"],
                             relief="flat", cursor="hand2",
                             padx=6, pady=2,
                             command=self._save_all_transcriptions)
        btn_save.pack(side="right", padx=(0, 5))

        # Separador fino
        tk.Frame(chat_container, bg=C["border"], height=1).pack(fill="x", padx=16)

        # ── Área de texto (chat) ────────────────────────────────────────
        self.text_area = scrolledtext.ScrolledText(
            chat_container,
            wrap="word",
            font=("Segoe UI", 10),
            bg="#0c0c1a",
            fg=C["text_primary"],
            insertbackground=C["text_primary"],
            selectbackground=C["accent"],
            relief="flat",
            padx=22,
            pady=14,
            spacing1=4,
            spacing3=4,
            borderwidth=0,
            highlightthickness=0,
        )
        self.text_area.pack(fill="both", expand=True, padx=0)
        self.text_area.configure(state="disabled")

        # ── Estilos de mensagem ─────────────────────────────────────────
        self.text_area.tag_configure("user_name",
                                     foreground=C["accent"],
                                     font=("Segoe UI", 9, "bold"),
                                     spacing1=12)
        self.text_area.tag_configure("user_msg",
                                     foreground=C["text_primary"],
                                     font=("Segoe UI", 10),
                                     lmargin1=12, lmargin2=12,
                                     spacing3=2)
        self.text_area.tag_configure("nila_name",
                                     foreground=C["success"],
                                     font=("Segoe UI", 9, "bold"),
                                     spacing1=12)
        self.text_area.tag_configure("nila_msg",
                                     foreground="#d0d0e8",
                                     font=("Segoe UI", 10),
                                     lmargin1=12, lmargin2=12,
                                     spacing3=2)
        self.text_area.tag_configure("timestamp",
                                     foreground=C["text_muted"],
                                     font=("Segoe UI", 8))
        self.text_area.tag_configure("system_msg",
                                     foreground=C["warning"],
                                     font=("Segoe UI", 9, "italic"),
                                     justify="center",
                                     spacing1=5, spacing3=5)
        self.text_area.tag_configure("divider",
                                     foreground=C["border"],
                                     font=("Segoe UI", 6),
                                     justify="center",
                                     spacing1=3, spacing3=3)

        # Mensagem de boas vindas
        self._chat_system_msg("Bem-vindo! Digite uma mensagem ou grave sua voz.")

        # ================================================================
        #  PAINEL INFERIOR (CARD FIXO)
        # ================================================================
        tk.Frame(main, bg=C["border"], height=1).pack(fill="x")

        bottom_panel = tk.Frame(main, bg=C["bg_card"])
        bottom_panel.pack(fill="x", side="bottom")

        # ── Modos de gravação ───────────────────────────────────────────
        mode_frame = tk.Frame(bottom_panel, bg=C["bg_card"], padx=18, pady=8)
        mode_frame.pack(fill="x")

        tk.Label(mode_frame, text="Modo:",
                 font=("Segoe UI", 9, "bold"),
                 fg=C["text_secondary"], bg=C["bg_card"]).pack(side="left", padx=(0, 8))

        self.mode_var = tk.StringVar(value="auto")
        modes = [
            ("Manual (botão)", "manual"),
            ("Automático (silêncio)", "auto"),
            ("Ativação (Nila)", "wakeword"),
            ("Contínuo", "continuous"),
        ]
        for text, val in modes:
            rb = tk.Radiobutton(mode_frame, text=text, variable=self.mode_var,
                                value=val, font=("Segoe UI", 9),
                                fg=C["text_primary"], bg=C["bg_card"],
                                selectcolor=C["bg_input"],
                                activebackground=C["bg_card"],
                                activeforeground=C["text_primary"],
                                cursor="hand2")
            rb.pack(side="left", padx=(0, 12))

        # ── Barra de volume ─────────────────────────────────────────────
        vol_frame = tk.Frame(bottom_panel, bg=C["bg_card"], padx=18)
        vol_frame.pack(fill="x", pady=(0, 6))

        vol_label_frame = tk.Frame(vol_frame, bg=C["bg_card"])
        vol_label_frame.pack(fill="x", pady=(0, 4))

        self.pulse_dot = PulsingDot(vol_label_frame, size=14)
        self.pulse_dot.configure(bg=C["bg_card"])
        self.pulse_dot.pack(side="left", padx=(0, 8))

        self.vol_label = tk.Label(vol_label_frame, text="Volume do Microfone:",
                                  font=("Segoe UI", 9),
                                  fg=C["text_muted"], bg=C["bg_card"])
        self.vol_label.pack(side="left")

        self.recording_status = tk.Label(vol_label_frame, text="",
                                         font=("Segoe UI", 9, "bold"),
                                         fg=C["text_muted"], bg=C["bg_card"])
        self.recording_status.pack(side="right")

        self.volume_bar = VolumeBar(vol_frame, width=600, height=6)
        self.volume_bar.configure(bg=C["bg_card"])
        self.volume_bar.pack(fill="x", expand=True)

        # Separador fino
        tk.Frame(bottom_panel, bg=C["border"], height=1).pack(fill="x", padx=14)

        # ── Área de input: botão gravar + campo de texto + enviar ───────
        input_area = tk.Frame(bottom_panel, bg=C["bg_card"], padx=14, pady=10)
        input_area.pack(fill="x")

        self.record_btn = tk.Button(input_area, text="  🎙  Gravar  ",
                                    font=("Segoe UI", 10, "bold"),
                                    bg=C["accent"], fg="white",
                                    activebackground=C["accent_hover"],
                                    activeforeground="white",
                                    relief="flat", cursor="hand2",
                                    padx=14, pady=8,
                                    command=self._toggle_recording)
        self.record_btn.pack(side="left", padx=(0, 10))

        # Input de texto
        self.text_input = tk.Entry(input_area,
                                   font=("Segoe UI", 11),
                                   bg=C["bg_input"],
                                   fg=C["text_primary"],
                                   insertbackground=C["text_primary"],
                                   relief="flat",
                                   highlightthickness=2,
                                   highlightbackground=C["border"],
                                   highlightcolor=C["accent"])
        self.text_input.pack(side="left", fill="x", expand=True, ipady=8, padx=(0, 8))
        self.text_input.bind("<Return>", lambda e: self._send_text_message())

        self.send_btn = tk.Button(input_area, text="  ➤  ",
                                  font=("Segoe UI", 12, "bold"),
                                  bg=C["success"], fg="white",
                                  activebackground="#00b396",
                                  activeforeground="white",
                                  relief="flat", cursor="hand2",
                                  padx=14, pady=6,
                                  command=self._send_text_message)
        self.send_btn.pack(side="left")

        # ── Footer (status) ─────────────────────────────────────────────
        footer = tk.Frame(bottom_panel, bg=C["bg_card"], padx=18, pady=4)
        footer.pack(fill="x")

        self.footer_label = tk.Label(footer, text="Pronto",
                                     font=("Segoe UI", 8),
                                     fg=C["text_muted"], bg=C["bg_card"])
        self.footer_label.pack(side="left")

        # SÓ desabilita o botao de gravar (texto funciona sempre!)
        self.record_btn.configure(state="disabled")
        print("[NILA UI] Interface carregada. Texto ATIVO. Gravacao aguardando Whisper.")
        
        # O container de chat que expande deve ser empacotado por ultimo
        # para nao empurrar o bottom_panel (fixo) para fora da tela
        chat_container.pack(side="top", fill="both", expand=True)
        
        threading.Thread(target=self._load_model, daemon=True).start()

        # ---- Inicia thread de lembretes ----
        self._start_reminder_thread()

        # ---- Restaura notas adesivas salvas ----
        self._restore_sticky_notes()

        # ---- ATALHOS DE TECLADO (PTT GLOBAL) ----
        self._start_global_hotkey()

    def _auth_spotify(self):
        """Tenta autenticar no Spotify."""
        if not spotify_manager:
            messagebox.showerror("Erro", "Módulo Spotify não encontrado!")
            return

        # Salva as chaves atuais antes de tentar
        self.config["spotify_client_id"] = self.sp_id_var.get()
        self.config["spotify_client_secret"] = self.sp_secret_var.get()
        self.config["spotify_redirect_uri"] = "http://127.0.0.1:9090"
        save_config(self.config)

        self.sp_status_label.configure(text="Autenticando... verifique seu navegador", fg=COLORS["warning"])
        self.root.update()

        def _auth_task():
            ok, msg = spotify_manager.authenticate()
            if ok:
                self.root.after(0, lambda: self.sp_status_label.configure(text="✅ Conectado com sucesso!", fg=COLORS["success"]))
            else:
                self.root.after(0, lambda: self.sp_status_label.configure(text=f"❌ Erro: {msg}", fg=COLORS["danger"]))

        threading.Thread(target=_auth_task, daemon=True).start()

    def _toggle_always_on_top(self):
        """Alterna a janela entre sempre no topo ou normal."""
        self.always_on_top = not self.always_on_top
        self.root.attributes("-topmost", self.always_on_top)
        if self.always_on_top:
            self.top_btn.configure(bg=COLORS["accent"], fg="white", text=" 📌 ON ")
            self._chat_system_msg("Modo 'Sempre no Topo' ATIVADO.")
        else:
            self.top_btn.configure(bg=COLORS["bg_input"], fg=COLORS["text_muted"], text=" 📌 ")
            self._chat_system_msg("Modo 'Sempre no Topo' DESATIVADO.")

    # ---- Atalho Global (PTT) ----
    def _start_global_hotkey(self):
        """Inicia o listener global para a tecla '='."""
        def on_press(key):
            try:
                # Verifica se a tecla pressionada e '='
                char = getattr(key, 'char', None)
                if char == '=':
                    self.root.after(0, self._on_ptt_press)
            except Exception: pass

        def on_release(key):
            try:
                char = getattr(key, 'char', None)
                if char == '=':
                    self.root.after(0, self._on_ptt_release)
            except Exception: pass

        self.hotkey_listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        self.hotkey_listener.start()
        print("[NILA] Atalho global PTT '=' iniciado.")

    # ---- Sistema de Logs ----
    def add_log(self, text, level="INFO"):
        """Adiciona uma mensagem ao sistema de logs global."""
        timestamp = time.strftime("%H:%M:%S")
        formatted = f"[{timestamp}] [{level}] {text}\n"
        print(formatted, end="") # Print para console real também
        
        if hasattr(self, 'log_window') and self.log_window and self.log_window.winfo_exists():
            self.log_window.add_text(formatted, level)

    def _open_log_window(self):
        """Abre ou foca a janela de logs."""
        if hasattr(self, 'log_window') and self.log_window and self.log_window.winfo_exists():
            self.log_window.lift()
            return
        
        self.log_window = LogWindow(self.root)
        self.add_log("Visualizador de Logs iniciado.")

    # ---- WhatsApp Bot Control ----
    def _toggle_whatsapp(self):
        """Liga/desliga o bot WhatsApp."""
        if self.whatsapp_running:
            self._stop_whatsapp()
        else:
            self._start_whatsapp()
        self._update_wa_ui()

    def _update_wa_ui(self):
        """Atualiza os textos e cores dos botões de WhatsApp em toda a interface."""
        C = COLORS
        # Botão da tela principal
        if hasattr(self, 'whatsapp_btn') and self.whatsapp_btn.winfo_exists():
            txt = "  WhatsApp: ON  " if self.whatsapp_running else "  WhatsApp: OFF  "
            bg  = C["success"] if self.whatsapp_running else C["bg_input"]
            fg  = "white" if self.whatsapp_running else C["text_secondary"]
            self.whatsapp_btn.configure(text=txt, bg=bg, fg=fg)
        
        # Botão da aba de configurações
        if hasattr(self, 'wa_tab_toggle_btn') and self.wa_tab_toggle_btn.winfo_exists():
            txt = "  🛑  Parar Bot do WhatsApp  " if self.whatsapp_running else "  🚀  Ligar Bot do WhatsApp  "
            bg  = C["danger"] if self.whatsapp_running else C["accent"]
            self.wa_tab_toggle_btn.configure(text=txt, bg=bg)
            
        # Label de status na aba
        if hasattr(self, 'wa_bot_status_lbl') and self.wa_bot_status_lbl.winfo_exists():
            txt = "• ONLINE" if self.whatsapp_running else "• OFFLINE"
            col = C["success"] if self.whatsapp_running else C["text_muted"]
            self.wa_bot_status_lbl.configure(text=txt, fg=col)

    def _start_whatsapp(self):
        """Inicia o bot WhatsApp em um subprocesso."""
        import subprocess
        try:
            script_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nila_whatsapp.py")
            if not os.path.exists(script_path):
                self._chat_system_msg("Arquivo nila_whatsapp.py nao encontrado!")
                return

            # Usa o mesmo Python que está rodando o transcrever.py
            # para garantir que todos os módulos (omnivoice, etc) estejam disponíveis
            python_exe = sys.executable

            self.whatsapp_process = subprocess.Popen(
                [python_exe, "-u", script_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
            )
            self.whatsapp_running = True
            self._update_wa_ui()
            self._chat_system_msg("WhatsApp: Bot iniciando... aguarde.")
            self.add_log("Iniciando WhatsApp Bot...")
            
            if hasattr(self, "footer_label") and self.footer_label.winfo_exists():
                self.footer_label.configure(text="WhatsApp Bot rodando...")
            
            threading.Thread(target=self._monitor_whatsapp, daemon=True).start()

        except Exception as e:
            self._chat_system_msg(f"WhatsApp: Erro ao iniciar → {e}")
            self.add_log(f"Erro ao iniciar WhatsApp: {e}", "ERROR")

    def _stop_whatsapp(self):
        """Para o bot WhatsApp."""
        try:
            if self.whatsapp_process and self.whatsapp_process.poll() is None:
                if sys.platform == "win32":
                    self.whatsapp_process.terminate()
                else:
                    self.whatsapp_process.terminate()
                self.whatsapp_process.wait(timeout=5)
        except Exception as e:
            print(f"[NILA] Erro ao parar WhatsApp: {e}")
            try:
                self.whatsapp_process.kill()
            except Exception:
                pass

        self.whatsapp_process = None
        self.whatsapp_running = False
        self._update_wa_ui()
        self._chat_system_msg("WhatsApp Bot DESATIVADO.")
        if hasattr(self, "footer_label") and self.footer_label.winfo_exists():
            self.footer_label.configure(text="Pronto")
        self.add_log("WhatsApp Bot parado manualmente.")
        print("[NILA] WhatsApp Bot parado.")

    def _monitor_whatsapp(self):
        """Monitora o subprocesso do WhatsApp, lê saída e exibe nos logs."""
        import time as _time
        while self.whatsapp_running and self.whatsapp_process:
            # Lê saída do processo linha a linha (evita deadlock no pipe)
            try:
                if self.whatsapp_process.stdout:
                    line = self.whatsapp_process.stdout.readline()
                    if line:
                        text = line.decode('utf-8', errors='replace').rstrip()
                        if text:
                            self.add_log(f"[WA] {text}")
                            # Detecta mensagens importantes
                            lt = text.lower()
                            if 'whatsapp conectado' in lt:
                                self.root.after(0, lambda: self._chat_system_msg("WhatsApp: Nila conectada!"))
                            elif 'erro' in lt or 'error' in lt:
                                self.root.after(0, lambda t=text: self._chat_system_msg(f"WA: {t}"))
                        continue
            except Exception:
                pass

            if self.whatsapp_process.poll() is not None:
                # Processo morreu sozinho
                self.whatsapp_running = False
                rc = self.whatsapp_process.returncode
                self.whatsapp_process = None
                self.root.after(0, self._update_wa_ui)
                self.root.after(0, lambda: self._chat_system_msg(f"WhatsApp Bot encerrou (code {rc})."))
                if hasattr(self, "footer_label") and self.footer_label.winfo_exists():
                    self.root.after(0, lambda: self.footer_label.configure(text="Pronto"))
                self.add_log(f"WhatsApp Bot encerrou inesperadamente com código {rc}.", "ERROR")
                break
            _time.sleep(0.1)

    # ---- Discord Bot Control ----
    def _toggle_discord(self):
        """Liga/desliga o bot Discord."""
        if self.discord_running:
            self._stop_discord()
        else:
            self._start_discord()

    def _start_discord(self):
        """Inicia o bot Discord em um subprocesso com captura de saida."""
        import subprocess
        try:
            token = self.config.get("discord_bot_token", "").strip()
            if not token:
                self._chat_system_msg("Discord: Token nao configurado. Va em Configuracoes → Discord.")
                return

            script_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nila_discord.py")
            if not os.path.exists(script_path):
                self._chat_system_msg("Arquivo nila_discord.py nao encontrado!")
                return

            python_exe = sys.executable

            # Captura stdout+stderr para detectar erros de token, intents, etc.
            self.discord_process = subprocess.Popen(
                [python_exe, "-u", script_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
            )
            self.discord_running = True
            self.discord_btn.configure(
                text="  Discord: ON  ",
                bg="#5865F2", fg="white",
                activebackground="#4752C4"
            )
            self._chat_system_msg("Discord: Bot iniciando... aguarde.")
            self.add_log("Iniciando Discord Bot...")
            if hasattr(self, "footer_label") and self.footer_label.winfo_exists():
                self.footer_label.configure(text="Discord Bot rodando...")

            threading.Thread(target=self._monitor_discord, daemon=True).start()

        except Exception as e:
            self._chat_system_msg(f"Discord: Erro ao iniciar → {e}")
            print(f"[NILA] Erro Discord: {e}")

    def _stop_discord(self):
        """Para o bot Discord."""
        try:
            if self.discord_process and self.discord_process.poll() is None:
                self.discord_process.terminate()
                try:
                    self.discord_process.wait(timeout=5)
                except Exception:
                    self.discord_process.kill()
        except Exception as e:
            print(f"[NILA] Erro ao parar Discord: {e}")

        self.discord_process = None
        self.discord_running = False
        self.discord_btn.configure(
            text="  Discord  ",
            bg="#1a1a38", fg=COLORS["text_muted"],
            activebackground=COLORS["bg_hover"]
        )
        self._chat_system_msg("Discord: Bot desativado.")
        self.footer_label.configure(text="Pronto")
        print("[NILA] Discord Bot parado.")

    def _monitor_discord(self):
        """Monitora o subprocesso do Discord, lê sua saída e exibe no chat."""
        import time
        last_lines = []
        while self.discord_running and self.discord_process:
            # Lê saída do processo linha a linha
            try:
                if self.discord_process.stdout:
                    line = self.discord_process.stdout.readline()
                    if line:
                        text = line.decode('utf-8', errors='replace').rstrip()
                        self.add_log(f"[DS] {text}")
                        # Detecta mensagens importantes e exibe no chat
                        lt = text.lower()
                        if 'nila discord bot online' in lt or 'logada como' in lt:
                            self.root.after(0, lambda t=text: self._chat_system_msg(f"Discord: Nila online! {t.split('como:')[-1].strip() if 'como:' in t.lower() else ''}"))
                        elif 'erro fatal' in lt or 'token inv' in lt:
                            self.root.after(0, lambda t=text: self._chat_system_msg(f"Discord ERRO: {t}"))
                        elif 'privileged intents' in lt:
                            self.root.after(0, lambda: self._chat_system_msg(
                                "Discord ERRO: Ative MESSAGE CONTENT INTENT em discord.com/developers → Bot"
                            ))
                        continue
            except Exception:
                pass

            if self.discord_process.poll() is not None:
                rc = self.discord_process.returncode
                self.discord_running = False
                self.discord_process = None
                self.add_log(f"Discord Bot encerrou (code {rc}).", "ERROR" if rc != 0 else "INFO")
                msg = "Discord: Bot encerrou"
                if rc != 0:
                    msg = f"Discord: Bot encerrou com erro (codigo {rc}). Verifique o Token nas Configuracoes."
                self.root.after(0, lambda m=msg: self.discord_btn.configure(
                    text="  Discord  ",
                    bg="#1a1a38", fg=COLORS["text_muted"],
                    activebackground=COLORS["bg_hover"]
                ))
                self.root.after(0, lambda m=msg: self._chat_system_msg(m))
                if hasattr(self, "footer_label") and self.footer_label.winfo_exists():
                    self.root.after(0, lambda: self.footer_label.configure(text="Pronto"))
                print(f"[NILA] Discord Bot encerrou (rc={rc}).")
                break
            time.sleep(0.1)

    # ---- WhatsApp Audio Toggle ----
    def _toggle_wa_audio(self):
        """Liga/desliga envio de audio no WhatsApp."""
        self.whatsapp_audio_enabled = not self.whatsapp_audio_enabled
        self.config["whatsapp_audio"] = self.whatsapp_audio_enabled
        
        # Sincroniza com a variável da aba de config se ela existir
        if hasattr(self, 'wa_audio_var'):
            self.wa_audio_var.set(self.whatsapp_audio_enabled)
        
        save_config(self.config)

        if self.whatsapp_audio_enabled:
            self.wa_audio_btn.configure(
                text="  WA Audio: ON  ",
                bg="#e67e22", fg="white"
            )
            self._chat_system_msg("WhatsApp Audio ATIVADO! Nila vai enviar audio no WhatsApp.")
        else:
            self.wa_audio_btn.configure(
                text="  WA Audio: OFF  ",
                bg=COLORS["bg_input"], fg=COLORS["text_secondary"]
            )
            self._chat_system_msg("WhatsApp Audio desativado.")

    # ---- TTS Toggle (na tela principal) ----
    def _toggle_tts(self):
        """Liga/desliga o TTS rapidamente."""
        self.tts_enabled = not self.tts_enabled
        self.config["tts_enabled"] = self.tts_enabled
        save_config(self.config)

        if self.tts_enabled:
            try:
                from nila_tts import init_tts
                init_tts()
                self.tts_btn.configure(
                    text="  Voz: ON  ",
                    bg=COLORS["accent"], fg="white"
                )
                self._chat_system_msg("Voz da Nila ATIVADA!")
            except Exception as e:
                self.tts_enabled = False
                self.config["tts_enabled"] = False
                save_config(self.config)
                self._chat_system_msg(f"Erro ao ativar TTS: {e}")
        else:
            try:
                from nila_tts import shutdown_tts
                shutdown_tts()
            except Exception:
                pass
            self.tts_btn.configure(
                text="  Voz: OFF  ",
                bg=COLORS["bg_input"], fg=COLORS["text_secondary"]
            )
            self._chat_system_msg("Voz da Nila desativada.")

    # ---- Enviar mensagem de texto ----
    def _send_text_message(self):
        """Envia mensagem digitada para a Nila."""
        text = self.text_input.get().strip()
        if not text:
            return

        print(f"[NILA UI] Enviando texto: {text}")
        self.text_input.delete(0, "end")

        # Exibe a mensagem do usuario no chat
        timestamp = datetime.now().strftime("%H:%M")
        self._chat_user_msg(text, timestamp)

        # Desabilita input enquanto processa
        self.send_btn.configure(state="disabled")
        self.text_input.configure(state="disabled")
        self.recording_status.configure(text="Nila esta pensando...", fg=COLORS["warning"])

        # Processa em thread separada
        def process():
            try:
                self.root.after(0, lambda: self._chat_nila_header())

                def stream_to_ui(chunk):
                    self.root.after(0, lambda c=chunk: self._chat_nila_chunk(c))

                def status_to_ui(status_text):
                    self.root.after(0, lambda s=status_text: self.recording_status.configure(
                        text=s, fg=COLORS["warning"]))

                def tool_feedback(msg):
                    self.root.after(0, lambda m=msg: self._chat_system_msg(m))

                ai_response = query_lm_studio(
                    text, stream_callback=stream_to_ui, status_callback=status_to_ui,
                    tool_callback=tool_feedback, root_window=self.root,
                    sticky_notes_list=self.sticky_notes
                )
                self.root.after(0, lambda: self._chat_nila_end())
                self.root.after(0, lambda: self.recording_status.configure(text="", fg=COLORS["text_muted"]))
                # Fala a resposta se TTS estiver ativado
                if self.tts_enabled and ai_response:
                    try:
                        from nila_tts import speak
                        speak(ai_response)
                    except Exception:
                        pass
            except Exception as e:
                self.root.after(0, lambda: self._chat_system_msg(f"Erro: {e}"))
            finally:
                self.root.after(0, lambda: self.send_btn.configure(state="normal"))
                self.root.after(0, lambda: self.text_input.configure(state="normal"))
                self.root.after(0, lambda: self.text_input.focus_set())

        threading.Thread(target=process, daemon=True).start()

    def _safe_insert(self, tags, text):
        if not hasattr(self, "text_area") or not self.text_area.winfo_exists():
            return
        clean_text = "".join(c for c in text if ord(c) <= 0xFFFF)
        try:
            self.text_area.configure(state="normal")
            self.text_area.insert("end", clean_text, tags)
            self.text_area.see("end")
            self.text_area.configure(state="disabled")
        except Exception:
            pass

    def _chat_user_msg(self, text, timestamp=None):
        if not hasattr(self, "text_area") or not self.text_area.winfo_exists():
            return
        if not timestamp:
            timestamp = datetime.now().strftime("%H:%M")
        self.text_area.configure(state="normal")
        self.text_area.insert("end", f"\nVoce  ", "user_name")
        self.text_area.insert("end", f"{timestamp}\n", "timestamp")
        self._safe_insert("user_msg", f"{text}\n")
        self.text_area.see("end")
        self.text_area.configure(state="disabled")

    def _chat_nila_header(self):
        if not hasattr(self, "text_area") or not self.text_area.winfo_exists():
            return
        self.text_area.configure(state="normal")
        self.text_area.insert("end", f"\nNila  ", "nila_name")
        self.text_area.insert("end", f"{datetime.now().strftime('%H:%M')}\n", "timestamp")
        self.text_area.see("end")
        self.text_area.configure(state="disabled")

    def _chat_nila_chunk(self, chunk):
        self._safe_insert("nila_msg", chunk)

    def _chat_nila_end(self):
        if not hasattr(self, "text_area") or not self.text_area.winfo_exists():
            return
        self.text_area.configure(state="normal")
        self.text_area.insert("end", "\n", "nila_msg")
        self.text_area.insert("end", "─" * 50 + "\n", "divider")
        self.text_area.see("end")
        self.text_area.configure(state="disabled")

    def _chat_system_msg(self, text):
        if not hasattr(self, "text_area") or not self.text_area.winfo_exists():
            return
        self.text_area.configure(state="normal")
        self.text_area.insert("end", f"\n{text}\n", "system_msg")
        self.text_area.see("end")
        self.text_area.configure(state="disabled")

    def _load_model(self):
        try:
            import whisper
            model_name = self.config.get("whisper_model", WHISPER_MODEL)
            import torch
            proc_device = self.config.get("processing_device", "cpu")
            if proc_device == "cuda" and not torch.cuda.is_available():
                print("[NILA] Atenção: CUDA não está disponível. Fazendo fallback do Whisper para 'cpu'.")
                proc_device = "cpu"

            # Carrega no dispositivo escolhido e força float32 para estabilidade
            self.whisper_model = whisper.load_model(model_name, device=proc_device).float()

            is_gpu = next(self.whisper_model.parameters()).is_cuda
            device_label = "GPU" if is_gpu else "CPU"
            status_text = f"Modelo '{model_name}' | {device_label}"
            print(f"[NILA] {status_text}")

            def update_ui():
                if not hasattr(self, 'status_label') or not self.status_label.winfo_exists():
                    return
                self.status_label.configure(text=status_text, fg=COLORS["success"])
                self.status_dot.delete("all")
                self.status_dot.create_oval(2, 2, 10, 10, fill=COLORS["success"], outline="")
                self.record_btn.configure(state="normal")
                self.footer_label.configure(text="Pronto")
                self._chat_system_msg("Microfone pronto! Agora voce tambem pode gravar.")

            self.root.after(0, update_ui)
        except Exception as e:
            err_msg = str(e)
            print(f"[NILA] Erro ao carregar modelo: {err_msg}")
            def update_ui_err(err=err_msg):
                if not hasattr(self, 'status_label') or not self.status_label.winfo_exists():
                    return
                self.status_label.configure(text=f"Erro: {err}", fg=COLORS["danger"])
                self.status_dot.delete("all")
                self.status_dot.create_oval(2, 2, 10, 10, fill=COLORS["danger"], outline="")
                self._chat_system_msg(f"Erro ao carregar Whisper: {err}\nMicrofone indisponivel, mas voce pode conversar por texto.")
            self.root.after(0, update_ui_err)

    def _toggle_recording(self):
        if self.is_recording:
            self._stop_recording()
        else:
            self._start_recording()

    def _start_recording(self):
        self.is_recording = True
        self.audio_chunks = []
        self.record_btn.configure(text=" Parar ", bg=COLORS["danger"],
                                  activebackground=COLORS["recording_glow"])
        self.pulse_dot.start()

        mode = self.mode_var.get()
        self.current_mode = mode

        mode_labels = {
            "manual": "Gravando... clique Parar",
            "auto": "Gravando... para no silencio",
            "wakeword": "Aguardando te ouvir chamar a Nila...",
            "continuous": "Modo continuo ativo",
        }
        self.recording_status.configure(text=mode_labels.get(mode, "Gravando..."),
                                        fg=COLORS["recording"])

        self.record_thread = threading.Thread(target=self._record_worker, daemon=True)
        self.record_thread.start()

    def _record_worker(self):
        """Thread de gravacao."""
        mode = self.current_mode
        input_device = self.config.get("input_device")

        # Usa a sample rate nativa do dispositivo
        self.native_sample_rate = get_device_sample_rate(input_device)
        native_sr = self.native_sample_rate

        silence_samples = 0
        max_silence = int(SILENCE_DURATION * native_sr)
        started_speaking = False

        def callback(indata, frames, time_info, status):
            nonlocal silence_samples, started_speaking
            if not self.is_recording:
                raise sd.CallbackAbort()
            if getattr(self, "is_processing_audio", False):
                return
            self.audio_chunks.append(indata.copy())
            volume = float(np.abs(indata).mean())
            # Normalizar para visualizacao (0-1, com boost)
            display_vol = min(volume * 15, 1.0)
            self.root.after(0, lambda v=display_vol: self.volume_bar.set_level(v))

            if mode in ["auto", "continuous", "wakeword"]:
                if volume > SILENCE_THRESHOLD:
                    started_speaking = True
                    silence_samples = 0
                elif started_speaking:
                    silence_samples += frames

        try:
            # Tenta abrir com a sample rate nativa, com fallback
            stream = None
            last_error = None
            for try_sr in [native_sr, 48000, 44100, 16000]:
                try:
                    stream = sd.InputStream(samplerate=try_sr, channels=CHANNELS,
                                            dtype="float32", callback=callback,
                                            blocksize=1024, device=input_device)
                    self.native_sample_rate = try_sr
                    native_sr = try_sr
                    max_silence = int(SILENCE_DURATION * native_sr)
                    break
                except Exception as e:
                    last_error = e
                    continue

            if stream is None:
                raise last_error or Exception("Nao foi possivel abrir o microfone")

            with stream:
                if mode == "manual":
                    # Espera ate o usuario clicar em parar
                    while self.is_recording:
                        sd.sleep(100)
                elif mode == "auto":
                    while self.is_recording:
                        sd.sleep(100)
                        if started_speaking and silence_samples >= max_silence:
                            break
                    self.root.after(0, self._finish_recording)
                    return
                elif mode in ["continuous", "wakeword"]:
                    while self.is_recording:
                        sd.sleep(100)
                        if started_speaking and silence_samples >= max_silence:
                            self.is_processing_audio = True
                            audio = self._get_audio_array()
                            self.audio_chunks = []
                            started_speaking = False
                            silence_samples = 0
                            if len(audio) > native_sr * 0.5:  # Min 0.5s
                                self._transcribe_audio(audio)
                            self.is_processing_audio = False
                            self.audio_chunks = []
                    return

        except sd.CallbackAbort:
            pass
        except Exception as e:
            self.root.after(0, lambda: messagebox.showerror(
                "Erro", f"Erro na gravacao:\n{e}"))
            self.root.after(0, self._reset_recording_ui)

    def _stop_recording(self):
        self.is_recording = False
        self.pulse_dot.stop()
        self.volume_bar.set_level(0)

        if self.current_mode in ["continuous", "wakeword"]:
            self._reset_recording_ui()
        else:
            # Processa o audio gravado (manual e auto)
            threading.Thread(target=self._process_after_stop, daemon=True).start()

    def _finish_recording(self):
        """Chamado quando modo auto detecta silencio."""
        self.is_recording = False
        self.pulse_dot.stop()
        self.volume_bar.set_level(0)
        threading.Thread(target=self._process_after_stop, daemon=True).start()

    def _process_after_stop(self):
        audio = self._get_audio_array()
        native_sr = getattr(self, 'native_sample_rate', 44100)
        
        if len(audio) > native_sr * 0.3:
            # Define UI para processando
            self.root.after(0, lambda: self.record_btn.configure(
                text=" Processando... ", bg=COLORS["warning"], state="disabled"))
            self.root.after(0, lambda: self.recording_status.configure(
                text="Transcrevendo audio...", fg=COLORS["warning"]))
            self._transcribe_audio(audio)
        else:
            self._reset_recording_ui()
            self.root.after(0, lambda: self.recording_status.configure(
                text="Audio muito curto", fg=COLORS["warning"]))

    def _get_audio_array(self):
        if not self.audio_chunks:
            return np.array([], dtype="float32")
        return np.concatenate(self.audio_chunks, axis=0).flatten()

    def _reset_recording_ui(self):
        self.root.after(0, lambda: self.record_btn.configure(
            text=" Gravar ", bg=COLORS["accent"],
            activebackground=COLORS["accent_hover"], state="normal"))
        self.root.after(0, lambda: self.recording_status.configure(
            text="", fg=COLORS["text_muted"]))

    def _transcribe_audio(self, audio):
        """Transcreve audio usando Whisper (roda em thread)."""
        self.root.after(0, lambda: self.footer_label.configure(text="Processando audio..."))

        native_sr = getattr(self, 'native_sample_rate', 44100)

        try:
            # Resample para 16kHz se necessario (Whisper exige 16kHz)
            if native_sr != WHISPER_SAMPLE_RATE:
                num_samples_16k = int(len(audio) * WHISPER_SAMPLE_RATE / native_sr)
                audio_16k = scipy_resample(audio, num_samples_16k).astype(np.float32)
            else:
                audio_16k = audio

            # Detecta se pode usar fp16 (GPU)
            use_fp16 = next(self.whisper_model.parameters()).is_cuda

            # Transcreve passando o array numpy direto
            # condition_on_previous_text=False previne que a IA alucine "letras aleatorias" quando ha cortes rapidos
            result = self.whisper_model.transcribe(
                audio_16k, 
                language="pt", 
                fp16=False, # Forçado como False para evitar o erro "expected scalar type Float but found Half"
                condition_on_previous_text=False
            )
            text = result["text"].strip()

            print(f"[NILA] Transcricao: '{text}'")

            if text:
                if self.current_mode == "wakeword":
                    clean_text = text.lower().replace(".", "").replace(",", "").replace("!", "").replace("?", "")
                    if "nila" not in clean_text.split() and not clean_text.startswith("nila"):
                        print(f"[NILA Wakeword] Ignorado (não chamou 'Nila'): '{text}'")
                        self.root.after(0, lambda: self.recording_status.configure(text="Aguardando te ouvir chamar a Nila...", fg=COLORS["recording"]))
                        return
                    print(f"[NILA Wakeword] Ativado com o texto: '{text}'")
                timestamp = datetime.now().strftime("%H:%M")
                
                # Exibe como mensagem do usuario no chat
                self.root.after(0, lambda: self._chat_user_msg(text, timestamp))
                
                # Chamada para o LM Studio
                self.root.after(0, lambda: self.recording_status.configure(
                    text="Nila esta pensando...", fg=COLORS["warning"]))
                
                self.root.after(0, lambda: self._chat_nila_header())
                
                def stream_to_ui(chunk):
                    self.root.after(0, lambda c=chunk: self._chat_nila_chunk(c))
                    
                def status_to_ui(status_text):
                    self.root.after(0, lambda s=status_text: self.recording_status.configure(
                        text=s, fg=COLORS["warning"]))

                def tool_feedback(msg):
                    self.root.after(0, lambda m=msg: self._chat_system_msg(m))

                ai_response = query_lm_studio(
                    text, stream_callback=stream_to_ui, status_callback=status_to_ui,
                    tool_callback=tool_feedback, root_window=self.root,
                    sticky_notes_list=self.sticky_notes
                )
                self.root.after(0, lambda: self._chat_nila_end())
                
                self.root.after(0, lambda: self.recording_status.configure(
                    text="", fg=COLORS["success"]))
                
                # Fala a resposta se TTS estiver ativado
                if self.tts_enabled and ai_response:
                    try:
                        from nila_tts import speak, is_speaking
                        speak(ai_response)
                        
                        # Aguarda o audio terminar completamente para o microfone não pegar a própria voz dela
                        while is_speaking() and self.is_recording:
                            sd.sleep(100)
                    except Exception:
                        pass
            else:
                self.root.after(0, lambda: self.recording_status.configure(
                    text="Nenhuma fala detectada", fg=COLORS["text_muted"]))

            if self.current_mode not in ["continuous", "wakeword"]:
                self.root.after(0, lambda: self._reset_recording_ui())
            else:
                msg = "Modo continuo. Escutando tudo." if self.current_mode == "continuous" else "Aguardando te ouvir chamar a Nila..."
                self.root.after(0, lambda: self.recording_status.configure(text=msg, fg=COLORS["recording"]))
            self.root.after(0, lambda: self.footer_label.configure(text="Pronto"))

        except Exception as e:
            print(f"[NILA] Erro na transcricao: {e}")
            import traceback
            traceback.print_exc()
            self.root.after(0, lambda: self._chat_system_msg(f"Erro: {e}"))
            self.root.after(0, lambda: self._reset_recording_ui())

    def _append_transcription_chunk(self, chunk):
        """Mantido para compatibilidade."""
        self._chat_nila_chunk(chunk)

    def _append_transcription(self, text):
        """Mantido para compatibilidade."""
        self._chat_system_msg(text)

    def _clear_transcriptions(self):
        self.text_area.configure(state="normal")
        self.text_area.delete("1.0", "end")
        self.text_area.configure(state="disabled")
        self._chat_system_msg("Conversa limpa.")

    def _save_all_transcriptions(self):
        content = self.text_area.get("1.0", "end").strip()
        if not content:
            messagebox.showinfo("Info", "Nenhuma conversa para salvar.")
            return

        filepath = filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Texto", "*.txt"), ("Todos", "*.*")],
            initialfile=f"nila_conversa_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        )
        if filepath:
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(content)
            self._chat_system_msg(f"Conversa salva!")

    # ---- NOTAS ADESIVAS ----
    def _show_notes_menu(self):
        """Mostra um menu para criar/gerenciar notas adesivas."""
        menu = tk.Menu(self.root, tearoff=0,
                       bg=COLORS["bg_card"], fg=COLORS["text_primary"],
                       activebackground=COLORS["accent"],
                       activeforeground="white",
                       font=("Segoe UI", 10))
        menu.add_command(label="Nova nota...", command=self._create_note_dialog)
        menu.add_separator()
        
        # Lista notas ativas
        notes = load_notes()
        if notes["notes"]:
            for note in notes["notes"]:
                text_preview = note["text"][:30] + ("..." if len(note["text"]) > 30 else "")
                nid = note["id"]
                menu.add_command(
                    label=f"X  {text_preview}",
                    command=lambda n=nid: self._close_note_by_id(n)
                )
        else:
            menu.add_command(label="Nenhuma nota ativa", state="disabled")
        
        # Posiciona o menu abaixo do botao
        try:
            x = self.notes_btn.winfo_rootx()
            y = self.notes_btn.winfo_rooty() + self.notes_btn.winfo_height()
            menu.tk_popup(x, y)
        except Exception:
            pass

    def _create_note_dialog(self):
        """Dialog para criar uma nova nota adesiva."""
        dialog = tk.Toplevel(self.root)
        dialog.title("Nova Nota Adesiva")
        dialog.geometry("400x250")
        dialog.configure(bg=COLORS["bg_card"])
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.attributes("-topmost", True)

        tk.Label(dialog, text="Texto da nota:",
                 font=("Segoe UI", 11, "bold"),
                 fg=COLORS["text_primary"], bg=COLORS["bg_card"]).pack(anchor="w", padx=20, pady=(15, 5))

        text_entry = tk.Text(dialog, font=("Segoe UI", 11),
                              bg=COLORS["bg_input"], fg=COLORS["text_primary"],
                              insertbackground=COLORS["text_primary"],
                              relief="flat", height=4,
                              highlightthickness=2,
                              highlightbackground=COLORS["border"],
                              highlightcolor=COLORS["accent"])
        text_entry.pack(fill="x", padx=20, pady=(0, 10))
        text_entry.focus_set()

        # Cores
        color_frame = tk.Frame(dialog, bg=COLORS["bg_card"])
        color_frame.pack(fill="x", padx=20, pady=(0, 10))

        tk.Label(color_frame, text="Cor:",
                 font=("Segoe UI", 10),
                 fg=COLORS["text_secondary"], bg=COLORS["bg_card"]).pack(side="left", padx=(0, 10))

        from nila_tools import STICKY_COLORS
        color_var = tk.StringVar(value="amarelo")
        for cname, cvals in STICKY_COLORS.items():
            rb = tk.Radiobutton(color_frame, text=cname.capitalize(),
                                variable=color_var, value=cname,
                                font=("Segoe UI", 9),
                                fg=cvals["fg"], bg=COLORS["bg_card"],
                                selectcolor=cvals["bg"],
                                activebackground=COLORS["bg_card"],
                                cursor="hand2")
            rb.pack(side="left", padx=3)

        def _create():
            note_text = text_entry.get("1.0", "end").strip()
            if not note_text:
                return
            color = color_var.get()
            note_data = add_note_data(note_text, color)
            self._spawn_sticky_note(note_data)
            dialog.destroy()
            self._chat_system_msg(f"Nota criada: {note_text[:40]}")

        tk.Button(dialog, text="Criar Nota",
                  font=("Segoe UI", 11, "bold"),
                  bg=COLORS["accent"], fg="white",
                  activebackground=COLORS["accent_hover"],
                  relief="flat", cursor="hand2",
                  padx=20, pady=8,
                  command=_create).pack(pady=(0, 15))

    def _spawn_sticky_note(self, note_data):
        """Cria uma janela de nota adesiva a partir dos dados."""
        def _on_close(nid):
            self.sticky_notes[:] = [n for n in self.sticky_notes if n.get("id") != nid]
        
        win = create_sticky_note_window(
            self.root, note_data["text"], note_data.get("color", "amarelo"),
            note_id=note_data["id"],
            pos_x=note_data.get("x"), pos_y=note_data.get("y"),
            on_close_callback=_on_close
        )
        self.sticky_notes.append({"id": note_data["id"], "window": win})

    def _close_note_by_id(self, note_id):
        """Fecha uma nota adesiva pelo ID."""
        for n in self.sticky_notes:
            if n["id"] == note_id:
                try:
                    n["window"].destroy()
                except Exception:
                    pass
                break
        self.sticky_notes[:] = [n for n in self.sticky_notes if n.get("id") != note_id]
        remove_note_data(note_id)

    def _restore_sticky_notes(self):
        """Restaura notas adesivas salvas ao iniciar."""
        try:
            notes = load_notes()
            for note_data in notes.get("notes", []):
                self._spawn_sticky_note(note_data)
            if notes.get("notes"):
                print(f"[NILA] {len(notes['notes'])} notas adesivas restauradas.")
        except Exception as e:
            print(f"[NILA] Erro ao restaurar notas: {e}")

    # ---- LEMBRETES (thread de background) ----
    def _start_reminder_thread(self):
        """Inicia a thread que verifica lembretes a cada 30 segundos."""
        self.reminder_thread_running = True
        def _reminder_loop():
            import time
            while self.reminder_thread_running:
                try:
                    reminders = check_reminders()
                    for rem in reminders:
                        ev = rem["event"]
                        minutes = rem["minutes_left"]
                        if minutes > 0:
                            msg = f"LEMBRETE: {ev['title']} em {minutes} minutos!"
                        else:
                            msg = f"LEMBRETE: {ev['title']} e AGORA!"
                        
                        # Mostra no chat
                        self.root.after(0, lambda m=msg: self._chat_system_msg(m))
                        
                        # Cria nota adesiva de lembrete
                        note_data = add_note_data(msg, "laranja")
                        self.root.after(0, lambda nd=note_data: self._spawn_sticky_note(nd))
                except Exception as e:
                    print(f"[NILA REMINDER] Erro: {e}")
                
                time.sleep(30)  # Verifica a cada 30 segundos
        
        threading.Thread(target=_reminder_loop, daemon=True).start()
        print("[NILA] Thread de lembretes iniciada.")

    # ---- PUSH TO TALK (PTT) ----
    def _on_ptt_press(self, event=None):
        """Chamado quando a tecla '=' e pressionada."""
        # Se estiver digitando no campo de texto da Nila, ignora o PTT
        try:
            if self.root.focus_get() == self.text_input:
                return
        except Exception: pass
            
        if not self.ptt_is_pressed:
            self.ptt_is_pressed = True
            if not self.is_recording:
                # Muda para modo manual temporariamente para o PTT
                self.mode_var.set("manual")
                # Bipe agudo (início)
                threading.Thread(target=lambda: winsound.Beep(1000, 100), daemon=True).start()
                self._start_recording()

    def _on_ptt_release(self, event=None):
        """Chamado quando a tecla '=' e solta."""
        if self.ptt_is_pressed:
            self.ptt_is_pressed = False
            if self.is_recording:
                # Bipe grave (fim)
                threading.Thread(target=lambda: winsound.Beep(600, 100), daemon=True).start()
                self._stop_recording()

    def _on_close(self):
        # Para o listener global
        if self.hotkey_listener:
            try: self.hotkey_listener.stop()
            except Exception: pass
            
        self.is_recording = False
        self.reminder_thread_running = False  # Para a thread de lembretes
        if self.stream:
            try:
                self.stream.close()
            except Exception:
                pass
        # Fecha todas as notas adesivas
        for n in self.sticky_notes:
            try:
                n["window"].destroy()
            except Exception:
                pass
        self.sticky_notes.clear()
        # Mata o bot WhatsApp se estiver rodando
        if self.whatsapp_process and self.whatsapp_process.poll() is None:
            try:
                self.whatsapp_process.terminate()
                self.whatsapp_process.wait(timeout=3)
            except Exception:
                try:
                    self.whatsapp_process.kill()
                except Exception:
                    pass
        # Desliga o TTS
        if self.tts_enabled:
            try:
                from nila_tts import shutdown_tts
                shutdown_tts()
            except Exception:
                pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = NilaApp()
    app.run()


