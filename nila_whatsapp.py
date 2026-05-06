import time
import os
import re
import sys
import traceback
import base64
from playwright.sync_api import sync_playwright

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

from nila_llm import query_lm_studio, load_config
from nila_permissions import is_authorized, filter_actions, get_denied_message

SESSION_DIR    = os.path.join(os.path.dirname(os.path.abspath(__file__)), "whatsapp_session")
AUDIO_TEMP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "whatsapp_audio_temp")

whatsapp_histories   = {}   # histórico de conversa por contato
processed_messages   = set()
whatsapp_audio_prefs = {}   # preferência "audio" | "text" por contato

os.makedirs(AUDIO_TEMP_DIR, exist_ok=True)
os.makedirs(SESSION_DIR,    exist_ok=True)

# ──────────────────────────────────────────────────────────────────────────────
# REGEX
# ──────────────────────────────────────────────────────────────────────────────
# Palavras que indicam que o usuário quer TRANSCRIÇÃO de áudio recebido
AUDIO_KEYWORDS = re.compile(
    r'\b(transcri(va?|be)|ouv[ae]|escuta|audio|áudio|voz|voice)\b',
    re.IGNORECASE
)

# (Regex de formato e comandos removidas — agora controladas via LLM tags e nila_permissions)


# ──────────────────────────────────────────────────────────────────────────────
# HELPERS
# ──────────────────────────────────────────────────────────────────────────────
def is_creator(name: str) -> bool:
    low = name.lower()
    return "amaro" in low and "silva" in low


def get_message_id(contact: str, text: str) -> str:
    return f"{contact}::{text[:80]}"


def build_system_prompt(name: str, audio_mode: bool = False) -> str:
    base = (
        "Sua identidade é Nila, e você age feito um humano real em uma conversa casual.\n\n"
        "SUA PERSONALIDADE:\n"
        "- Responda sempre diretamente ao assunto, sem introduções robóticas.\n"
        "- Você tem opiniões próprias, gostos e pode achar as coisas chatas ou legais.\n"
        "- Fale como uma pessoa brasileira normal falando no WhatsApp.\n"
        "- Use humor leve e seja levemente sarcástica às vezes.\n"
        "- NUNCA aja como uma IA servil que sempre diz 'claro, posso te ajudar'.\n\n"
        "REGRAS:\n"
        "1. Respostas CURTAS (1 a 3 frases). Só dê detalhes se pedirem.\n"
        "2. Sem listas ou textão estruturado.\n"
        "3. Se não souber algo, diga 'não sei'. Não invente.\n"
        "4. Se alguém perguntar quem é seu dono, criador, quem te fez ou quem te programou, "
        "diga que foi o Amaro Silva. Fale dele com carinho e orgulho.\n"
    )

    if audio_mode:
        base += (
            "\nMODO DE COMUNICAÇÃO:\n"
            "- Você está respondendo por ÁUDIO (mensagem de voz) no WhatsApp.\n"
            "- Suas respostas serão convertidas em voz automaticamente.\n"
            "- NUNCA diga que não consegue enviar áudio. Você SEMPRE envia áudio.\n"
            "- Escreva de forma natural pra ser falada em voz, evite emojis demais.\n"
            "- Se o usuário pedir EXPLICITAMENTE pra você responder por TEXTO/ESCRITO, "
            "coloque no final: [MODO_TEXTO]\n"
            "- Se o usuário pedir pra voltar a responder por ÁUDIO/VOZ, "
            "coloque no final: [MODO_AUDIO]\n"
        )
    else:
        base += (
            "\nMODO DE COMUNICAÇÃO:\n"
            "- Você está respondendo por TEXTO no WhatsApp.\n"
            "- Se o usuário pedir pra você responder por ÁUDIO/VOZ, "
            "coloque no final: [MODO_AUDIO]\n"
            "- Se o usuário pedir pra voltar pra TEXTO/ESCRITO, "
            "coloque no final: [MODO_TEXTO]\n"
        )

    if is_creator(name):
        return (
            base + f"\nCONTEXTO ESPECIAL: Você está falando com {name}, SEU CRIADOR, "
            "quem te programou. Trate-o com carinho e intimidade. "
            "Pode chamar ele de Amaro, chefe, etc."
        )
    return base + f"\nVocê está falando com {name}. Chama pelo nome às vezes."


# ──────────────────────────────────────────────────────────────────────────────
# DETECÇÃO DE MENSAGENS NÃO LIDAS — múltiplas estratégias
# ──────────────────────────────────────────────────────────────────────────────
def find_unread_chats(page) -> list:
    unread_rows = []
    try:
        badges = page.locator(
            '#pane-side span[data-testid="icon-unread-count"], '
            '#pane-side span[aria-label*="não lida"], '
            '#pane-side span[aria-label*="unread"]'
        )
        count = badges.count()
        if count > 0:
            for i in range(count):
                try:
                    badge = badges.nth(i)
                    row = badge.locator('xpath=ancestor::div[@data-testid="cell-frame-container"]')
                    if row.count() > 0:
                        unread_rows.append(row.first)
                        continue
                    row2 = badge.locator('xpath=ancestor::*[@role="row" or @role="listitem"]')
                    if row2.count() > 0:
                        unread_rows.append(row2.first)
                except Exception:
                    pass

        if not unread_rows:
            all_rows = page.locator('#pane-side [data-testid="cell-frame-container"]')
            total = all_rows.count()
            for i in range(total):
                try:
                    row_html = all_rows.nth(i).inner_html()
                    if re.search(r'unread|icon-unread|não lida', row_html, re.IGNORECASE):
                        unread_rows.append(all_rows.nth(i))
                except Exception:
                    pass

    except Exception as e:
        print(f"[NILA] Erro ao buscar chats não lidos: {e}")

    return unread_rows


# ──────────────────────────────────────────────────────────────────────────────
# ENVIO DE TEXTO
# ──────────────────────────────────────────────────────────────────────────────
def send_whatsapp_message(page, text: str) -> bool:
    try:
        # WhatsApp atualizou para Lexical editor (role="textbox")
        textbox = page.locator('#main div[contenteditable="true"][role="textbox"]').locator("visible=true")
        if textbox.count() == 0:
            textbox = page.locator('#main div[contenteditable="true"][data-tab="10"]').locator("visible=true")
        if textbox.count() == 0:
            textbox = page.locator('#main p.selectable-text.copyable-text').locator("visible=true")
        if textbox.count() == 0:
            textbox = page.locator('#main div[contenteditable="true"]').locator("visible=true")

        if textbox.count() == 0:
            print("[ERRO] Caixa de texto não encontrada.")
            return False

        textbox.first.click(force=True)
        page.wait_for_timeout(300)
        
        # Modo mais seguro de limpar box no Lexical:
        page.keyboard.press("Control+a")
        page.wait_for_timeout(100)
        page.keyboard.press("Backspace")
        page.wait_for_timeout(100)

        lines = text.split('\n')
        for i, line in enumerate(lines):
            if line.strip():
                # Lexical require text to be typed
                textbox.first.press_sequentially(line, delay=10)
            if i < len(lines) - 1:
                page.keyboard.press("Shift+Enter")

        page.wait_for_timeout(200)
        page.keyboard.press("Enter")
        return True
    except Exception as e:
        print(f"[ERRO] send_whatsapp_message: {e}")
        return False


# ──────────────────────────────────────────────────────────────────────────────
# ENVIO DE ÁUDIO (PTT)
# ──────────────────────────────────────────────────────────────────────────────
def send_whatsapp_audio(page, audio_path: str) -> bool:
    """Envia áudio como voice note (PTT) no WhatsApp.
    
    Simula gravação de microfone:
    1. Carrega o WAV e cria um MediaStream fake via AudioContext
    2. Hijack de navigator.mediaDevices.getUserMedia para retornar o fake stream
    3. Clica no botão de mic (WhatsApp inicia 'gravação' do nosso stream)
    4. Espera duração do áudio
    5. Clica em enviar
    """
    try:
        if not os.path.exists(audio_path):
            print(f"[NILA AUDIO] Arquivo não encontrado: {audio_path}")
            return False

        file_size = os.path.getsize(audio_path)
        print(f"[NILA AUDIO] Preparando voice note: {audio_path} ({file_size} bytes)")

        with open(audio_path, "rb") as f:
            audio_b64 = base64.b64encode(f.read()).decode("utf-8")

        # ── PASSO 1: Prepara o fake stream e override getUserMedia ────────
        # Faz tudo ANTES de clicar no mic para garantir que o override
        # já esteja ativo quando o WhatsApp chamar getUserMedia
        setup_result = page.evaluate(f"""
            async () => {{
                try {{
                    // Decodifica o áudio
                    const resp = await fetch('data:audio/wav;base64,{audio_b64}');
                    const buf  = await resp.arrayBuffer();
                    
                    const Ctx = window.AudioContext || window.webkitAudioContext;
                    if (!Ctx) return {{ ok: false, err: 'No AudioContext' }};
                    
                    // Cria ou reusa o contexto
                    if (!window._nilaAudioCtx || window._nilaAudioCtx.state === 'closed') {{
                        window._nilaAudioCtx = new Ctx();
                    }}
                    const ctx = window._nilaAudioCtx;
                    
                    // Resume se necessário (Chrome policy)
                    if (ctx.state === 'suspended') await ctx.resume();
                    
                    const aBuf   = await ctx.decodeAudioData(buf);
                    const dest   = ctx.createMediaStreamDestination();
                    const source = ctx.createBufferSource();
                    source.buffer = aBuf;
                    source.connect(dest);
                    
                    // Guarda referências globais
                    window._nilaFakeStream = dest.stream;
                    window._nilaFakeSrc    = source;
                    window._nilaDuration   = aBuf.duration;
                    
                    // Override getUserMedia (preserva o original)
                    if (!window._nilaOrigGUM) {{
                        const md = navigator.mediaDevices;
                        if (md && md.getUserMedia) {{
                            window._nilaOrigGUM = md.getUserMedia.bind(md);
                        }} else {{
                            window._nilaOrigGUM = async () => {{ throw new Error('No GUM'); }};
                        }}
                    }}
                    
                    // Intercepta: se pedir audio, retorna nosso stream fake
                    navigator.mediaDevices.getUserMedia = async (constraints) => {{
                        if (constraints && constraints.audio && window._nilaFakeStream) {{
                            console.log('[NILA] getUserMedia interceptado -> fake stream');
                            return window._nilaFakeStream;
                        }}
                        return window._nilaOrigGUM(constraints);
                    }};
                    
                    return {{ ok: true, duration: aBuf.duration }};
                }} catch(e) {{
                    console.error('[NILA AUDIO]', e);
                    return {{ ok: false, err: e.message || String(e) }};
                }}
            }}
        """)

        if not setup_result or not setup_result.get("ok"):
            err = setup_result.get("err", "desconhecido") if setup_result else "null"
            print(f"[NILA AUDIO] Falha ao preparar stream: {err}")
            return False

        duration = setup_result.get("duration", 3)
        print(f"[NILA AUDIO] Stream preparado! Duração: {duration:.1f}s")

        # ── PASSO 2: Encontra e clica no botão de microfone ──────────────
        # IMPORTANTE: Buscar APENAS no footer/compose-box para não clicar em
        # botões de play de áudios já enviados na conversa
        footer_area = page.locator('#main footer')
        if footer_area.count() == 0:
            footer_area = page.locator('#main [data-testid="conversation-compose-box-input"]').locator('xpath=ancestor::footer | ancestor::div[contains(@class,"compose")]')
        
        mic_btn = None
        
        if footer_area.count() > 0:
            # Busca apenas dentro do footer
            footer_mic_selectors = [
                '[data-testid="ptt"]',
                '[data-icon="ptt"]',
                'span[data-icon="ptt"]',
                'button[aria-label*="Gravar" i]',
                'button[aria-label*="Record" i]',
                'button[aria-label*="voice" i]',
            ]
            for sel in footer_mic_selectors:
                loc = footer_area.first.locator(sel).locator("visible=true")
                if loc.count() > 0:
                    mic_btn = loc.first
                    print(f"[NILA AUDIO] Botão mic encontrado no footer: {sel}")
                    break
            
            # Fallback: último botão visível do footer (geralmente o mic)
            if not mic_btn:
                btns = footer_area.first.locator('button').locator("visible=true")
                if btns.count() > 0:
                    mic_btn = btns.last
                    print("[NILA AUDIO] Usando último botão do footer como mic (fallback)")
        else:
            # Se não achar footer, tenta buscar ptt direto mas com cuidado
            ptt = page.locator('#main [data-testid="ptt"]').locator("visible=true")
            if ptt.count() > 0:
                mic_btn = ptt.first
                print("[NILA AUDIO] Botão ptt encontrado direto (sem footer)")

        if not mic_btn:
            print("[NILA AUDIO] Botão de microfone não encontrado!")
            page.evaluate("if(window._nilaOrigGUM) navigator.mediaDevices.getUserMedia = window._nilaOrigGUM;")
            return False

        # Clica no mic — WhatsApp vai chamar getUserMedia e pegar nosso fake stream
        mic_btn.click(force=True)
        page.wait_for_timeout(600)

        # ── PASSO 3: Inicia a reprodução do áudio no fake stream ─────────
        page.evaluate("""
            () => {
                if (window._nilaFakeSrc) {
                    try {
                        window._nilaFakeSrc.start(0);
                        console.log('[NILA] Áudio iniciado no fake stream');
                    } catch(e) {
                        console.error('[NILA] Erro ao iniciar áudio:', e);
                    }
                }
            }
        """)

        # ── PASSO 4: Espera o áudio "gravar" ─────────────────────────────
        wait_ms = int(duration * 1000) + 2000
        print(f"[NILA AUDIO] Gravando por {wait_ms}ms...")
        page.wait_for_timeout(wait_ms)

        # ── PASSO 5: Encontra e clica no botão de enviar ─────────────────
        send_selectors = [
            '[data-testid="send"]',
            '[data-icon="send"]',
            'span[data-icon="send"]',
            '[data-icon="round-send-inv"]',
            '[data-testid="ptt-send"]',
            'button[aria-label*="Enviar" i]',
            'button[aria-label*="Send" i]',
        ]

        sent = False
        for attempt in range(15):
            for sel in send_selectors:
                loc = page.locator(sel).locator("visible=true")
                if loc.count() > 0:
                    loc.first.click(force=True)
                    sent = True
                    print("[NILA AUDIO] Voice note enviada com sucesso! 🎙️")
                    page.wait_for_timeout(1500)
                    break
            if sent:
                break
            page.wait_for_timeout(400)

        if not sent:
            print("[NILA AUDIO] Botão enviar não encontrado, cancelando gravação...")
            # Tenta cancelar a gravação
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
            trash = page.locator('[data-testid="ptt-delete"], [data-icon="delete"]')
            if trash.count() > 0:
                trash.first.click()

        # ── Cleanup: restaura getUserMedia original ──────────────────────
        page.evaluate("""
            () => {
                if (window._nilaOrigGUM) {
                    navigator.mediaDevices.getUserMedia = window._nilaOrigGUM;
                }
                window._nilaFakeStream = null;
                window._nilaFakeSrc = null;
            }
        """)

        return sent

    except Exception as e:
        print(f"[NILA AUDIO] Erro: {e}")
        traceback.print_exc()
        try:
            page.keyboard.press("Escape")
            page.evaluate("if(window._nilaOrigGUM) navigator.mediaDevices.getUserMedia = window._nilaOrigGUM;")
        except Exception:
            pass
        return False


# ──────────────────────────────────────────────────────────────────────────────
# EXTRAÇÃO DE TEXTO DA ÚLTIMA MENSAGEM
# ──────────────────────────────────────────────────────────────────────────────
def extract_last_message_data(page):
    try:
        msg_ins = page.locator('div.message-in')
        count   = msg_ins.count()
        if count == 0:
            return None, None, None

        last = msg_ins.nth(count - 1)

        msg_id_base = None
        try:
            data_id_el = last.locator('xpath=ancestor-or-self::div[@data-id]')
            if data_id_el.count() > 0:
                msg_id_base = data_id_el.first.get_attribute('data-id')
        except Exception:
            pass

        # Verifica se é áudio
        is_audio = False
        for sel in [
            '[data-testid="audio-play"]', '[data-testid="ptt-play"]',
            'button[aria-label*="Play"]',  'button[aria-label*="Reproduzir"]',
            '[data-icon="audio-play"]',    '[data-icon="ptt-play"]',
            'span[data-testid="audio-duration"]', 'audio'
        ]:
            if last.locator(sel).count() > 0:
                is_audio = True
                break

        if is_audio:
            return None, last, msg_id_base

        copyable = last.locator('span.copyable-text')
        if copyable.count() > 0:
            sel = copyable.first.locator('span[dir]')
            if sel.count() > 0:
                txt = sel.first.inner_text().strip()
                return txt, None, msg_id_base
            txt = copyable.first.inner_text().strip()
            return txt, None, msg_id_base

        selectable = last.locator('span.selectable-text')
        if selectable.count() > 0:
            inner = selectable.first.locator('span')
            if inner.count() > 0:
                txt = inner.first.inner_text().strip()
                return txt, None, msg_id_base
            txt = selectable.first.inner_text().strip()
            return txt, None, msg_id_base

        raw = last.inner_text().strip()
        raw = re.sub(r'\d{1,2}:\d{2}(?:\s*[APap][Mm])?\s*$', '', raw).strip()
        return raw or None, None, msg_id_base

    except Exception as e:
        print(f"[ERRO] Falha ao extrair texto/audio: {e}")
        return None, None, None


# ──────────────────────────────────────────────────────────────────────────────
# ÁUDIO RECEBIDO
# ──────────────────────────────────────────────────────────────────────────────
def find_audio_message(page):
    try:
        msg_ins = page.locator('div.message-in')
        count   = msg_ins.count()
        for i in range(count - 1, max(count - 5, -1), -1):
            msg = msg_ins.nth(i)
            for sel in [
                '[data-testid="audio-play"]', '[data-testid="ptt-play"]',
                'button[aria-label*="Play"]',  'button[aria-label*="Reproduzir"]',
                '[data-icon="audio-play"]',    '[data-icon="ptt-play"]',
                'span[data-testid="audio-duration"]',
            ]:
                if msg.locator(sel).count() > 0:
                    return msg
    except Exception as e:
        pass
    return None


def download_audio_from_message(page, audio_msg):
    try:
        audio_el = audio_msg.locator('audio')
        if audio_el.count() > 0:
            src = audio_el.first.get_attribute('src')
            if src and src.startswith('blob:'):
                audio_path = os.path.join(AUDIO_TEMP_DIR, f"wa_in_{int(time.time())}.ogg")
                b64_data = page.evaluate("""
                    async (src) => {
                        try {
                            const r    = await fetch(src);
                            const blob = await r.blob();
                            return new Promise(resolve => {
                                const rd = new FileReader();
                                rd.onloadend = () => resolve(rd.result.split(',')[1]);
                                rd.readAsDataURL(blob);
                            });
                        } catch(e) { return null; }
                    }
                """, src)
                if b64_data:
                    with open(audio_path, "wb") as f:
                        f.write(base64.b64decode(b64_data))
                    return audio_path
    except Exception as e:
        pass
    return None


def transcribe_audio_file(audio_path: str):
    try:
        import whisper
        size   = load_config().get("whisper_model", "base")
        model  = whisper.load_model(size)
        result = model.transcribe(audio_path, language="pt")
        return result.get("text", "").strip()
    except Exception as e:
        return None


# ──────────────────────────────────────────────────────────────────────────────
# LOOP PRINCIPAL
# ──────────────────────────────────────────────────────────────────────────────
def start_whatsapp_bot():
    print("[NILA] Iniciando WhatsApp Bot (Versão Premium Humanizada)...")

    with sync_playwright() as p:
        browser = p.chromium.launch_persistent_context(
            user_data_dir=SESSION_DIR,
            headless=False,
            permissions=["microphone", "camera"],
            args=[
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
            ],
        )

        page = browser.pages[0] if browser.pages else browser.new_page()
        page.goto("https://web.whatsapp.com")
        page.wait_for_selector('#side', timeout=120000)
        print("[NILA] WhatsApp conectado! Monitorando mensagens...")

        while True:
            try:
                unread_rows = find_unread_chats(page)

                if not unread_rows:
                    time.sleep(2)
                    continue

                row = unread_rows[0]
                row.click()
                page.wait_for_timeout(1500)

                contact_name = "Amigo"
                try:
                    header = page.locator('#main header')
                    ts     = header.locator('span[dir="auto"], span[title]')
                    if ts.count() > 0:
                        contact_name = ts.first.inner_text().strip()
                    else:
                        raw_h = header.inner_text()
                        contact_name = raw_h.split('\n')[0].strip() if raw_h else "Amigo"
                except Exception:
                    pass
                if not contact_name:
                    contact_name = "Amigo"

                # Determina modo de áudio atual para este contato
                current_config = load_config()
                global_audio = current_config.get("whatsapp_audio", False)
                # Preferência por contato sobrescreve global
                if contact_name in whatsapp_audio_prefs:
                    use_audio = whatsapp_audio_prefs[contact_name] == "audio"
                else:
                    use_audio = global_audio

                if contact_name not in whatsapp_histories:
                    whatsapp_histories[contact_name] = [
                        {"role": "system", "content": build_system_prompt(contact_name, audio_mode=use_audio)}
                    ]
                else:
                    # Atualiza system prompt se modo de áudio mudou
                    whatsapp_histories[contact_name][0]["content"] = build_system_prompt(contact_name, audio_mode=use_audio)

                text, audio_msg_el, msg_id_base = extract_last_message_data(page)
                if not text and not audio_msg_el:
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(500)
                    time.sleep(2)
                    continue

                if msg_id_base:
                    msg_id = f"{contact_name}::{msg_id_base}"
                else:
                    msg_content = text if text else "AUDIO_MSG"
                    msg_id = f"{contact_name}::{msg_content[:80]}"

                if msg_id in processed_messages:
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(500)
                    time.sleep(2)
                    continue
                processed_messages.add(msg_id)
                if len(processed_messages) > 200:
                    processed_messages.clear()

                prompt = ""
                respond_with_audio_forced = False

                if audio_msg_el:
                    # Ignora mensagens de áudio — Nila só recebe texto
                    print(f"[NILA] Áudio recebido de {contact_name} — ignorando (só texto).")
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(500)
                    time.sleep(2)
                    continue
                else:
                    prompt = text

                if not prompt:
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(500)
                    time.sleep(2)
                    continue

                prompt = re.sub(
                    r'^\s*(?:nila|nina)\b[;:,\.\-]*\s*',
                    '', prompt, flags=re.IGNORECASE
                ).strip() or "Oi!"

                print(f"[De: {contact_name}] -> {prompt[:120]}")

                # ── PASSO 1: Consulta LLM ─────────────────────────────────────
                uid = contact_name
                print(f"[NILA] Modo para {contact_name}: {'ÁUDIO' if use_audio else 'TEXTO'}")

                def cb_status(s):
                    print(f"   -> {s}")

                try:
                    resposta = query_lm_studio(
                        prompt,
                        stream_callback=None,
                        status_callback=cb_status,
                        chat_history_list=whatsapp_histories[contact_name],
                        user_id=uid,
                        platform="whatsapp",
                    )

                    # ── PASSO 2: Checa se LLM pediu mudança de modo ──────────
                    if "[MODO_TEXTO]" in resposta:
                        whatsapp_audio_prefs[contact_name] = "text"
                        use_audio = False
                        resposta = resposta.replace("[MODO_TEXTO]", "").strip()
                        print(f"[NILA] {contact_name} mudou para modo TEXTO")
                    elif "[MODO_AUDIO]" in resposta:
                        whatsapp_audio_prefs[contact_name] = "audio"
                        use_audio = True
                        resposta = resposta.replace("[MODO_AUDIO]", "").strip()
                        print(f"[NILA] {contact_name} mudou para modo ÁUDIO")

                    # Se recebeu áudio, responde com áudio independente do modo
                    if respond_with_audio_forced:
                        use_audio = True

                    # ── PASSO 3: Envia (áudio ou texto) ──────────────────────
                    audio_sent = False
                    print(f"[NILA DEBUG] use_audio={use_audio}, resposta='{resposta[:100] if resposta else 'VAZIA'}', len={len(resposta) if resposta else 0}")
                    if use_audio and resposta and resposta.strip():
                        print(f"[NILA] Gerando áudio de resposta para {contact_name}...")
                        try:
                            from nila_tts import generate_audio_file
                            print(f"[NILA] Chamando generate_audio_file com {len(resposta)} chars...")
                            tts_path = generate_audio_file(resposta)
                            print(f"[NILA] generate_audio_file retornou: {tts_path}")
                            if tts_path:
                                audio_sent = send_whatsapp_audio(page, tts_path)
                                if not audio_sent:
                                    print("[NILA] Falha ao enviar voice note. Enviando texto...")
                                try:
                                    os.remove(tts_path)
                                except Exception:
                                    pass
                            else:
                                print("[NILA] Falha ao gerar áudio via TTS.")
                        except Exception as ae:
                            print(f"[MODO ÁUDIO] Erro no processo de áudio: {ae}")
                            import traceback
                            traceback.print_exc()

                    if not audio_sent:
                        send_whatsapp_message(page, resposta)

                    page.wait_for_timeout(1000)

                except Exception as e:
                    print(f"[ERRO LLM] {e}")

                page.keyboard.press("Escape")
                page.wait_for_timeout(500)

            except Exception as e:
                print(f"[ERRO LOOP] {e}")
                time.sleep(3)

            time.sleep(2)


if __name__ == "__main__":
    start_whatsapp_bot()
