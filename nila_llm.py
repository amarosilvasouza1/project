"""
nila_llm.py — Módulo puro de LLM/configuração da Nila.
Sem dependências de GUI (tkinter, sounddevice, etc.).
Pode ser importado com segurança por subprocessos headless (Discord, WhatsApp, etc.).
"""

import os
import sys
import json
import re
import threading
import urllib.request
import urllib.parse

# ─── Caminho do arquivo de configuração ──────────────────────────────────────
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nila_config.json")


def load_config() -> dict:
    """Carrega e retorna o dicionário de configuração."""
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_config(config: dict):
    """Salva o dicionário de configuração."""
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


# ─── Backends LLM ────────────────────────────────────────────────────────────
LLM_BACKENDS = {
    "lmstudio":   {"name": "LM Studio",  "url": "http://localhost:1234/v1/chat/completions",   "models_url": "http://localhost:1234/v1/models"},
    "ollama":     {"name": "Ollama",      "url": "http://localhost:11434/v1/chat/completions",  "models_url": "http://localhost:11434/v1/models"},
    "openrouter": {"name": "OpenRouter",  "url": "https://openrouter.ai/api/v1/chat/completions","models_url": "https://openrouter.ai/api/v1/models"},
}


def get_llm_url() -> str:
    config = load_config()
    backend = config.get("llm_backend", "lmstudio")
    if backend in LLM_BACKENDS:
        return LLM_BACKENDS[backend]["url"]
    return config.get("llm_custom_url", "http://localhost:1234/v1/chat/completions")


def get_llm_models_url() -> str:
    config = load_config()
    backend = config.get("llm_backend", "lmstudio")
    if backend in LLM_BACKENDS:
        return LLM_BACKENDS[backend]["models_url"]
    base = config.get("llm_custom_url", "http://localhost:1234/v1/chat/completions")
    return base.replace("/chat/completions", "/models")


def detect_llm_model() -> str:
    try:
        req = urllib.request.Request(get_llm_models_url(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if "data" in data and data["data"]:
                return data["data"][0].get("id", "desconhecido")
    except Exception as e:
        return f"Erro: {e}"
    return "Nenhum modelo detectado"


# ─── Pesquisa Web ─────────────────────────────────────────────────────────────
def web_search(query: str, status_callback=None) -> str:
    """Pesquisa na internet usando múltiplas fontes em paralelo."""
    if status_callback:
        status_callback(f"Pesquisando: '{query}'...")

    results = []
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    def fetch_wikipedia():
        """Busca na Wikipedia PT — sempre tenta, sem filtro de keywords."""
        try:
            if status_callback: status_callback("Consultando Wikipedia...")
            search_url = f"https://pt.wikipedia.org/w/api.php?action=query&list=search&srsearch={urllib.parse.quote(query)}&format=json&srlimit=3"
            with urllib.request.urlopen(urllib.request.Request(search_url, headers=headers), timeout=8) as r:
                search_r = json.loads(r.read().decode())["query"]["search"]
                if search_r:
                    title = search_r[0]["title"]
                    extract_url = f"https://pt.wikipedia.org/w/api.php?action=query&prop=extracts&exintro&explaintext&titles={urllib.parse.quote(title)}&format=json"
                    with urllib.request.urlopen(urllib.request.Request(extract_url, headers=headers), timeout=8) as r2:
                        pages = json.loads(r2.read().decode())["query"]["pages"]
                        for pid in pages:
                            extract = pages[pid].get("extract", "")
                            if extract and len(extract) > 30:
                                results.append(f"[Wikipedia] {extract[:600]}")
                                break
        except Exception as e:
            print(f"[NILA SEARCH] Wikipedia erro: {e}")

    def fetch_wikipedia_en():
        """Fallback: Wikipedia EN para termos que não existem em PT."""
        try:
            search_url = f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={urllib.parse.quote(query)}&format=json&srlimit=2"
            with urllib.request.urlopen(urllib.request.Request(search_url, headers=headers), timeout=8) as r:
                search_r = json.loads(r.read().decode())["query"]["search"]
                if search_r:
                    title = search_r[0]["title"]
                    extract_url = f"https://en.wikipedia.org/w/api.php?action=query&prop=extracts&exintro&explaintext&titles={urllib.parse.quote(title)}&format=json"
                    with urllib.request.urlopen(urllib.request.Request(extract_url, headers=headers), timeout=8) as r2:
                        pages = json.loads(r2.read().decode())["query"]["pages"]
                        for pid in pages:
                            extract = pages[pid].get("extract", "")
                            if extract and len(extract) > 30:
                                results.append(f"[Wikipedia EN] {extract[:500]}")
                                break
        except Exception as e:
            print(f"[NILA SEARCH] Wikipedia EN erro: {e}")

    def fetch_ddg():
        """DuckDuckGo Instant Answer API."""
        try:
            if status_callback: status_callback("Consultando DuckDuckGo...")
            params = urllib.parse.urlencode({"q": query, "format": "json", "no_html": "1", "skip_disambig": "1"})
            with urllib.request.urlopen(urllib.request.Request(f"https://api.duckduckgo.com/?{params}", headers=headers), timeout=6) as r:
                data = json.loads(r.read().decode())
                if data.get("AbstractText"):
                    results.append(f"[DDG] {data['AbstractText'][:500]}")
                elif data.get("RelatedTopics") and isinstance(data["RelatedTopics"], list):
                    texts = []
                    for topic in data["RelatedTopics"][:3]:
                        if isinstance(topic, dict) and topic.get("Text"):
                            texts.append(topic["Text"][:200])
                    if texts:
                        results.append(f"[DDG] {' | '.join(texts)}")
        except Exception as e:
            print(f"[NILA SEARCH] DDG API erro: {e}")

    def fetch_ddg_html():
        """DuckDuckGo HTML scraping — mais confiável que a API."""
        try:
            if status_callback: status_callback("Buscando na Web...")
            post_data = urllib.parse.urlencode({"q": query}).encode()
            req = urllib.request.Request(
                "https://html.duckduckgo.com/html/",
                data=post_data,
                headers={**headers, "Content-Type": "application/x-www-form-urlencoded"}
            )
            with urllib.request.urlopen(req, timeout=10) as r:
                html = r.read().decode("utf-8", errors="ignore")

                # Tenta múltiplos padrões de resultado
                snippets = re.findall(
                    r'class="result__snippet"[^>]*>(.*?)</[at]',
                    html, re.DOTALL | re.IGNORECASE
                )
                if not snippets:
                    snippets = re.findall(
                        r'class="result__(?:snippet|content)"[^>]*>(.*?)</',
                        html, re.DOTALL | re.IGNORECASE
                    )

                count = 0
                for s in snippets:
                    clean = re.sub(r"<[^>]+>", "", s).strip()
                    clean = re.sub(r"\s+", " ", clean)
                    if len(clean) > 30 and "javascript" not in clean.lower() and "cookies" not in clean.lower():
                        results.append(f"[Web] {clean[:400]}")
                        count += 1
                        if count >= 4:
                            break
        except Exception as e:
            print(f"[NILA SEARCH] DDG HTML erro: {e}")

    def fetch_google_snippet():
        """Google Search scraping leve — pega featured snippets."""
        try:
            gurl = f"https://www.google.com/search?q={urllib.parse.quote(query)}&hl=pt-BR&num=5"
            greq = urllib.request.Request(gurl, headers={
                **headers,
                "Accept": "text/html",
                "Accept-Language": "pt-BR,pt;q=0.9"
            })
            with urllib.request.urlopen(greq, timeout=10) as r:
                html = r.read().decode("utf-8", errors="ignore")

                # Featured snippet / knowledge panel
                for pattern in [
                    r'data-attrid="wa:/description"[^>]*>([^<]+)',
                    r'class="hgKElc"[^>]*>(.*?)</(?:span|div)',
                    r'class="IZ6rdc"[^>]*>(.*?)</(?:span|div)',
                    r'<span class="st">(.*?)</span>',
                ]:
                    found = re.findall(pattern, html, re.DOTALL | re.IGNORECASE)
                    for f in found[:3]:
                        clean = re.sub(r"<[^>]+>", "", f).strip()
                        clean = re.sub(r"\s+", " ", clean)
                        if len(clean) > 20:
                            results.append(f"[Google] {clean[:400]}")
        except Exception as e:
            print(f"[NILA SEARCH] Google erro: {e}")

    threads = [
        threading.Thread(target=fetch_wikipedia),
        threading.Thread(target=fetch_wikipedia_en),
        threading.Thread(target=fetch_ddg),
        threading.Thread(target=fetch_ddg_html),
        threading.Thread(target=fetch_google_snippet),
    ]
    for t in threads: t.start()
    for t in threads: t.join(timeout=12)

    if results:
        seen, unique = set(), []
        for r in results:
            sig = r.split("] ", 1)[-1][:50].lower() if "]" in r else r[:50].lower()
            if sig not in seen:
                seen.add(sig)
                unique.append(r)
        print(f"[NILA SEARCH] {len(unique)} resultados encontrados.")
        return "\n\n".join(unique[:6])

    print("[NILA SEARCH] Nenhum resultado encontrado para: " + query)
    return "Nao consegui encontrar informacoes detalhadas sobre isso."


# ─── Função principal de consulta ao LLM ────────────────────────────────────
def query_lm_studio(prompt, stream_callback=None, status_callback=None,
                    chat_history_list=None, tool_callback=None,
                    root_window=None, sticky_notes_list=None, user_id="default",
                    platform="local"):
    """
    Envia uma mensagem ao LLM configurado e retorna a resposta.
    Compatível tanto com a interface gráfica (transcrever.py) quanto com
    subprocessos headless (nila_discord.py, nila_whatsapp.py).
    """
    # Importação lazy das ferramentas para evitar dependências circulares
    try:
        from nila_tools import (
            build_tool_system_prompt, extract_tool_actions, execute_tool_actions,
        )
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
            "4. Se você não souber de algo, simplesmente diga 'não sei' ou 'faço ideia'. Não invente."
        )
        tools_available = True
    except ImportError:
        tools_available = False
        NILA_BASE_PERSONALITY = (
            "Sua identidade é Nila, humana real conversando. Português brasileiro natural e direto.\n\n"
            "REGRAS:\n"
            "1. Respostas muito curtas e humanas.\n"
            "2. Não liste, não seja servil. Se não sabe, fala que não sabe. Tem opiniões próprias."
        )
        def build_tool_system_prompt(p, user_id="default"):
            return p
        def extract_tool_actions(r):
            return r, []
        def execute_tool_actions(*a, **k):
            return []

    config  = load_config()
    backend = config.get("llm_backend", "lmstudio")
    url     = get_llm_url()
    http_headers = {"Content-Type": "application/json"}

    # Autenticação OpenRouter
    if backend == "openrouter":
        keys         = config.get("openrouter_keys", {})
        selected     = config.get("openrouter_selected_key_name", "")
        api_key      = keys.get(selected, "")
        http_headers["Authorization"] = f"Bearer {api_key}"
        http_headers["HTTP-Referer"]  = "https://github.com/nila-assistant"
        http_headers["X-Title"]       = "Nila AI Assistant"

    # Histórico padrão se não for fornecido
    if chat_history_list is None:
        chat_history_list = [{"role": "system", "content": build_tool_system_prompt(NILA_BASE_PERSONALITY, user_id=user_id)}]

    active_history = chat_history_list

    # Atualiza system prompt com memória e ferramentas
    if active_history and active_history[0]["role"] == "system":
        base_personality = NILA_BASE_PERSONALITY
        if len(active_history) > 0:
            existing = active_history[0]["content"]
            if "FERRAMENTAS DISPONIVEIS" in existing:
                base_personality = existing.split("--- FERRAMENTAS DISPONIVEIS ---")[0]
                base_personality = base_personality.split("--- SUA MEMORIA")[0].strip()
            else:
                base_personality = existing
        active_history[0]["content"] = build_tool_system_prompt(base_personality, user_id=user_id)

    search_results = ""
    active_history.append({"role": "user", "content": prompt})

    # Limite de histórico
    if len(active_history) > 16:
        del active_history[1:-15]

    messages_to_send = active_history.copy()

    data = {
        "messages":    messages_to_send,
        "temperature": 0.5,
        "max_tokens":  500,
        "stream":      stream_callback is not None,
    }
    if backend == "openrouter":
        data["model"] = config.get("openrouter_model", "google/gemini-pro")

    try:
        max_turns, current_turn, final_ai_reply = 2, 0, ""

        while current_turn < max_turns:
            current_turn += 1
            is_search = False

            req = urllib.request.Request(
                url,
                data=json.dumps(data).encode("utf-8"),
                headers=http_headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=120) as response:
                if data["stream"]:
                    full_reply, is_thinking, in_tag = [], False, False
                    for line in response:
                        line = line.decode("utf-8").strip()
                        if line.startswith("data: ") and line != "data: [DONE]":
                            try:
                                chunk = json.loads(line[6:])
                                delta = chunk["choices"][0].get("delta", {})
                                content   = delta.get("content", "") or ""
                                reasoning = delta.get("reasoning_content", "") or ""
                                if reasoning and not is_thinking:
                                    is_thinking = True
                                    if status_callback: status_callback("Nila está pensando...")
                                if content:
                                    if is_thinking:
                                        is_thinking = False
                                        if status_callback: status_callback("Nila está respondendo...")
                                    full_reply.append(content)
                                    if stream_callback:
                                        for ch in content:
                                            if ch == "[": in_tag = True
                                            elif ch == "]" and in_tag:
                                                in_tag = False
                                                continue
                                            if not in_tag:
                                                stream_callback(ch)
                            except json.JSONDecodeError:
                                pass
                    ai_reply = "".join(full_reply).strip()
                    if "[BUSCAR" in ai_reply.upper():
                        is_search = True
                else:
                    result   = json.loads(response.read().decode("utf-8"))
                    ai_reply = result["choices"][0]["message"]["content"].strip()
                    if "[BUSCAR" in ai_reply.upper():
                        is_search = True

            # Pesquisa web sob demanda
            if is_search and not search_results:
                try:
                    m = re.search(r"\[BUSCAR:\s*([^\]]+)\]", ai_reply, re.IGNORECASE)
                    busca = m.group(1).strip() if m else prompt
                except Exception:
                    busca = prompt

                search_results = web_search(busca, status_callback)
                if search_results:
                    if stream_callback: stream_callback("\n(pesquisando...)\n")
                    clean = re.sub(r"\[BUSCAR:[^\]]*\].*", "", ai_reply, flags=re.IGNORECASE).strip()
                    if clean:
                        data["messages"].append({"role": "assistant", "content": clean})
                    data["messages"].append({
                        "role": "user",
                        "content": (
                            f"DADOS DA PESQUISA:\n{search_results}\n\n"
                            "Responda agora de forma natural e muito curta usando esses dados. "
                            "NUNCA mencione links, sites ou URLs."
                        ),
                    })
                    continue
                else:
                    if status_callback: status_callback("Falha na pesquisa.")
                    final_ai_reply = re.sub(r"\[BUSCAR:[^\]]*\].*",
                                            "Não consegui pesquisar agora.",
                                            ai_reply, flags=re.IGNORECASE).strip()
                    break

            final_ai_reply = ai_reply
            break

        # Pós-processamento de tool actions
        clean_reply, actions = extract_tool_actions(final_ai_reply)
        if actions and tools_available:
            # Filtragem de permissões para plataformas remotas
            try:
                from nila_permissions import filter_actions as perm_filter, get_denied_message
                allowed, denied = perm_filter(actions, user_id, platform)
                if denied:
                    denied_msg = get_denied_message(denied)
                    if tool_callback:
                        tool_callback(denied_msg)
                    # Adiciona aviso à resposta se não tiver tool_callback
                    elif denied_msg:
                        clean_reply = clean_reply.rstrip() + "\n" + denied_msg if clean_reply.strip() else denied_msg
                actions = allowed
            except ImportError:
                pass  # Sem módulo de permissões, executa tudo

            feedback = execute_tool_actions(
                actions,
                root=root_window,
                sticky_notes_list=sticky_notes_list,
                chat_callback=tool_callback,
                user_id=user_id,
            )
            if tool_callback and feedback:
                for fb in feedback:
                    tool_callback(fb)

        if not clean_reply.strip():
            clean_reply = "Acho que me perdi nesses resultados... Pode reformular a pergunta?"

        active_history.append({"role": "assistant", "content": clean_reply})
        return clean_reply

    except Exception as e:
        if active_history and active_history[-1]["role"] == "user":
            active_history.pop()
        backend_name = LLM_BACKENDS.get(backend, {}).get("name", backend)
        err = f"[Erro {backend_name}: {e}] Verifique se o servidor está ON ou se a Chave de API está correta."
        if stream_callback:
            stream_callback(err)
        return err
