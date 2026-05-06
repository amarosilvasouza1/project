"""
NILA TTS - Modulo de Text-to-Speech
Usa OmniVoice (modelo neural multilingual) para gerar voz de alta qualidade.
Fallback para pyttsx3 se OmniVoice nao estiver disponivel.
Reproduz audio pelo dispositivo de saida configurado nas preferencias.

OTIMIZACOES:
- Warmup na inicializacao (esquenta CUDA kernels)
- Fala frase por frase (comeca a tocar a 1a frase enquanto gera a 2a)
"""

import threading
import queue
import re
import sys
import os
import json
import time
import numpy as np

# Engine TTS global (roda em thread dedicada pra nao bloquear a UI)
_tts_queue = queue.Queue()
_tts_thread = None
_tts_running = False
_tts_model = None
_tts_backend = None  # "omnivoice" ou "pyttsx3"
_tts_render_all = False # "fast" ou "full"
_is_currently_playing = False

# Caminho do config
_CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nila_config.json")
# Pasta temporaria para arquivos de audio TTS
_TEMP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tts_temp")
os.makedirs(_TEMP_DIR, exist_ok=True)

# Sample rate do OmniVoice
_OMNIVOICE_SR = 24000
# Instruct compartilhado (para nao reprocessar toda vez)
_OMNIVOICE_INSTRUCT = "female, young adult, portuguese accent"


def _get_output_device():
    """Retorna o ID do dispositivo de saida configurado, ou None para usar o padrao."""
    try:
        if os.path.exists(_CONFIG_FILE):
            with open(_CONFIG_FILE, "r", encoding="utf-8") as f:
                config = json.load(f)
            device_id = config.get("output_device")
            if device_id is not None:
                import sounddevice as sd
                devices = sd.query_devices()
                if device_id < len(devices) and devices[device_id]["max_output_channels"] > 0:
                    print(f"[NILA TTS] Usando saida: {devices[device_id]['name']}")
                    return device_id
    except Exception as e:
        print(f"[NILA TTS] Erro ao ler config de saida: {e}")
    return None


def _get_processing_device():
    """Retorna 'cuda' ou 'cpu' conforme configuracao."""
    try:
        if os.path.exists(_CONFIG_FILE):
            with open(_CONFIG_FILE, "r", encoding="utf-8") as f:
                config = json.load(f)
            return config.get("processing_device", "cpu")
    except Exception:
        pass
    return "cpu"


def _play_audio(audio_data, sample_rate, device_id=None):
    """Reproduz audio numpy pelo dispositivo de saida especificado."""
    try:
        import sounddevice as sd
        
        if audio_data.dtype != np.float32:
            audio_data = audio_data.astype(np.float32)
        
        max_val = np.max(np.abs(audio_data))
        if max_val > 1.0:
            audio_data = audio_data / max_val
        
        sd.play(audio_data, samplerate=sample_rate, device=device_id, blocking=True)
        
    except Exception as e:
        print(f"[NILA TTS] Erro ao reproduzir audio: {e}")


def _split_sentences(text):
    """Divide texto em frases para falar uma por vez (reduz latencia percebida)."""
    # Divide por pontuacao + espaco
    parts = re.split(r'(?<=[.!?])\s+', text)
    # Remove partes vazias e muito curtas
    return [p.strip() for p in parts if p.strip() and len(p.strip()) > 2]


def _init_kokoro():
    """Tenta inicializar o Kokoro TTS. Retorna o modelo ou None."""
    try:
        import torch
        from kokoro import KPipeline
        
        proc_device = _get_processing_device()
        device_map = "cuda:0" if proc_device == "cuda" else "cpu"
        
        print(f"[NILA TTS] Carregando Kokoro TTS ({device_map})...")
        model = KPipeline(lang_code='p')  # Portugues (pt-br)
        print("[NILA TTS] Kokoro TTS carregado!")
        
        # Warmup
        print("[NILA TTS] Fazendo warmup do Kokoro...")
        t0 = time.time()
        try:
            list(model("Oi.", voice="pf_dora", speed=1.0))
        except Exception:
            pass
        print(f"[NILA TTS] Warmup concluido em {time.time()-t0:.1f}s")
        
        return model
        
    except Exception as e:
        err_msg = str(e).encode('ascii', 'replace').decode('ascii')
        print(f"[NILA TTS] Erro ao carregar Kokoro: {err_msg[:200]}")
        return None


def _init_omnivoice():
    """Tenta inicializar o OmniVoice. Retorna o modelo ou None."""
    try:
        # Desabilita Xet storage (bloqueado em alguns Windows)
        os.environ["HF_HUB_DISABLE_XET"] = "1"
        os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
        
        import torch
        from omnivoice import OmniVoice
        
        proc_device = _get_processing_device()
        device_map = "cuda:0" if proc_device == "cuda" else "cpu"
        dtype = torch.float16 if proc_device == "cuda" else torch.float32
        
        print(f"[NILA TTS] Carregando OmniVoice ({device_map}, {dtype})...")
        model = OmniVoice.from_pretrained("k2-fsa/OmniVoice", device_map=device_map, dtype=dtype)
        print("[NILA TTS] OmniVoice carregado!")
        
        # === WARMUP: gera uma frase curta pra esquentar CUDA kernels ===
        print("[NILA TTS] Fazendo warmup do modelo...")
        t0 = time.time()
        try:
            _ = model.generate(text="Oi.", instruct=_OMNIVOICE_INSTRUCT)
        except Exception:
            pass
        print(f"[NILA TTS] Warmup concluido em {time.time()-t0:.1f}s")
        
        return model
        
    except Exception as e:
        err_msg = str(e).encode('ascii', 'replace').decode('ascii')
        print(f"[NILA TTS] Erro ao carregar OmniVoice: {err_msg[:200]}")
        return None


def _init_pyttsx3_fallback():
    """Fallback: inicializa pyttsx3 caso OmniVoice falhe."""
    try:
        import pyttsx3
        
        if sys.platform == 'win32':
            try:
                import pythoncom
                pythoncom.CoInitialize()
            except Exception:
                pass
        
        engine = pyttsx3.init()
        voices = engine.getProperty('voices')
        
        for v in voices:
            name_lower = v.name.lower() if v.name else ""
            id_lower = v.id.lower() if v.id else ""
            if 'portug' in name_lower or 'brazil' in name_lower or 'maria' in name_lower or 'pt-br' in id_lower:
                engine.setProperty('voice', v.id)
                print(f"[NILA TTS] Fallback pyttsx3 - Voz: {v.name}")
                break
        
        engine.setProperty('rate', 180)
        engine.setProperty('volume', 1.0)
        print("[NILA TTS] Fallback pyttsx3 iniciado.")
        return engine
        
    except Exception as e:
        print(f"[NILA TTS] Erro no fallback pyttsx3: {e}")
        return None


def _tts_worker():
    """Thread dedicada do TTS."""
    global _tts_model, _tts_running, _tts_backend, _tts_render_all
    
    # Le o config pra ver o backend preferido
    config = {}
    try:
        if os.path.exists(_CONFIG_FILE):
            with open(_CONFIG_FILE, "r", encoding="utf-8") as f:
                config = json.load(f)
            preferred_backend = config.get("tts_backend", "omnivoice")
        else:
            preferred_backend = "omnivoice"
    except Exception:
        preferred_backend = "omnivoice"

    # Tenta Inicializar
    if preferred_backend == "kokoro":
        _tts_model = _init_kokoro()
        if _tts_model is not None:
            _tts_backend = "kokoro"
    elif preferred_backend == "omnivoice":
        _tts_model = _init_omnivoice()
        if _tts_model is not None:
            _tts_backend = "omnivoice"
    
    # Carrega flag de renderização completa
    _tts_render_all = config.get("tts_render_all", False)

    # Fallbacks se falhou
    if _tts_backend is None and preferred_backend != "kokoro":
        _tts_model = _init_kokoro()
        if _tts_model is not None: _tts_backend = "kokoro"
        
    if _tts_backend is None and preferred_backend != "omnivoice":
        _tts_model = _init_omnivoice()
        if _tts_model is not None: _tts_backend = "omnivoice"
        
    if _tts_backend is None:
        print("[NILA TTS] Usando pyttsx3 como ultimo fallback...")
        _tts_model = _init_pyttsx3_fallback()
        if _tts_model is not None:
            _tts_backend = "pyttsx3"
        else:
            print("[NILA TTS] Nenhum backend TTS disponivel!")
            _tts_running = False
            return
    
    print(f"[NILA TTS] Backend ativo: {_tts_backend} - Pronto!")
    
    # Pega o dispositivo de saida configurado
    output_device = _get_output_device()
    
    # Loop principal
    while _tts_running:
        try:
            text = _tts_queue.get(timeout=0.2)
            if text is None:
                break
            
            _is_currently_playing = True
            clean = _clean_for_speech(text)
            if not clean:
                _is_currently_playing = False
                continue
            
            if _tts_backend == "omnivoice":
                _speak_omnivoice_fast(clean, output_device)
            elif _tts_backend == "kokoro":
                _speak_kokoro_fast(clean, output_device)
            elif _tts_backend == "pyttsx3":
                _speak_pyttsx3(clean, output_device)
            _is_currently_playing = False
                
        except queue.Empty:
            continue
        except Exception as e:
            err_msg = str(e).encode('ascii', 'replace').decode('ascii')
            print(f"[NILA TTS] Erro no worker: {err_msg[:200]}")
    
    # Cleanup
    if _tts_backend == "pyttsx3" and _tts_model:
        try:
            _tts_model.stop()
        except Exception:
            pass
    
    if sys.platform == 'win32' and _tts_backend == "pyttsx3":
        try:
            import pythoncom
            pythoncom.CoUninitialize()
        except Exception:
            pass
    
    print("[NILA TTS] Engine encerrado.")


def _speak_omnivoice_fast(text, output_device):
    """Gera e reproduz fala usando OmniVoice."""
    global _tts_render_all
    
    # Se configurado para renderizar tudo ou se o texto for curto, gera direto
    if _tts_render_all or len(_split_sentences(text)) <= 1:
        _speak_omnivoice_single(text, output_device)
        return
    
    # Multiplas frases (modo padrao): gera e toca uma por vez
    sentences = _split_sentences(text)
    print(f"[NILA TTS] Dividido em {len(sentences)} frases para reduzir latencia")
    for i, sentence in enumerate(sentences):
        if not _tts_running: break
        if not _tts_queue.empty(): break
        _speak_omnivoice_single(sentence, output_device, label=f"[{i+1}/{len(sentences)}]")


def _speak_omnivoice_single(text, output_device, label=""):
    """Gera e reproduz uma unica frase com OmniVoice."""
    try:
        t0 = time.time()
        
        audio_list = _tts_model.generate(
            text=text,
            instruct=_OMNIVOICE_INSTRUCT
        )
        
        gen_time = time.time() - t0
        
        if audio_list and len(audio_list) > 0:
            audio = audio_list[0]
            if isinstance(audio, np.ndarray) and len(audio) > 0:
                duration = len(audio) / _OMNIVOICE_SR
                print(f"[NILA TTS] {label} Gerado em {gen_time:.1f}s ({duration:.1f}s audio)")
                _play_audio(audio, _OMNIVOICE_SR, output_device)
            
    except Exception as e:
        err_msg = str(e).encode('ascii', 'replace').decode('ascii')
        print(f"[NILA TTS] Erro OmniVoice: {err_msg[:200]}")


def _speak_kokoro_fast(text, output_device):
    """Gera e reproduz fala usando Kokoro."""
    global _tts_render_all
    
    if _tts_render_all:
        _speak_kokoro_single(text, output_device, buffer_all=True)
        return
        
    sentences = _split_sentences(text)
    if len(sentences) <= 1:
        _speak_kokoro_single(text, output_device)
        return
    for i, sentence in enumerate(sentences):
        if not _tts_running: break
        if not _tts_queue.empty(): break
        _speak_kokoro_single(sentence, output_device, label=f"[{i+1}/{len(sentences)}]")


def _speak_kokoro_single(text, output_device, label="", buffer_all=False):
    """Gera e reproduz uma unica frase com Kokoro."""
    try:
        t0 = time.time()
        generator = _tts_model(text, voice="pf_dora", speed=1.0, split_pattern=r'\n+')
        
        all_audio = []
        for chunk in generator:
            graphemes, phonemes, audio = chunk
            if hasattr(audio, 'cpu'):
                audio = audio.cpu().numpy()
            elif hasattr(audio, 'numpy'):
                audio = audio.numpy()
                
            if isinstance(audio, np.ndarray) and len(audio) > 0:
                if buffer_all:
                    all_audio.append(audio)
                else:
                    _play_audio(audio, 24000, output_device)
        
        if buffer_all and all_audio:
            full_audio = np.concatenate(all_audio)
            _play_audio(full_audio, 24000, output_device)
            
        print(f"[NILA TTS] {label} Kokoro gerou em {time.time()-t0:.1f}s")
    except Exception as e:
        err_msg = str(e).encode('ascii', 'replace').decode('ascii')
        print(f"[NILA TTS] Erro Kokoro: {err_msg[:200]}")


def _speak_pyttsx3(text, output_device):
    """Gera e reproduz fala usando pyttsx3 (fallback)."""
    wav_path = os.path.join(_TEMP_DIR, f"nila_speech_{threading.get_ident()}.wav")
    try:
        _tts_model.save_to_file(text, wav_path)
        _tts_model.runAndWait()
        
        if os.path.exists(wav_path) and os.path.getsize(wav_path) > 100:
            from scipy.io.wavfile import read as wav_read
            sample_rate, data = wav_read(wav_path)
            
            if data.dtype == np.int16:
                audio = data.astype(np.float32) / 32768.0
            else:
                audio = data.astype(np.float32)
            
            _play_audio(audio, sample_rate, output_device)
            
    except Exception as e:
        print(f"[NILA TTS] Erro pyttsx3: {e}")
    finally:
        try:
            if os.path.exists(wav_path):
                os.remove(wav_path)
        except Exception:
            pass


def _clean_for_speech(text):
    """Limpa texto para pronuncia natural."""
    if not text or not text.strip():
        return ""
    
    clean = re.sub(r'[^\w\s.,!?;:\-\'"áàâãéèêíîóôõúûçÁÀÂÃÉÈÊÍÎÓÔÕÚÛÇ]', '', text)
    clean = re.sub(r'\s+', ' ', clean).strip()
    clean = re.sub(r'\b[kK]{2,}\b', '', clean)
    clean = re.sub(r'\b[hH][aA]([hH][aA])+\b', '', clean)
    clean = re.sub(r'\.{2,}', '.', clean)
    
    return clean.strip()


def init_tts():
    """Inicializa o TTS em thread dedicada."""
    global _tts_thread, _tts_running
    
    if _tts_running:
        return
    
    _tts_running = True
    _tts_thread = threading.Thread(target=_tts_worker, daemon=True)
    _tts_thread.start()
    print("[NILA TTS] Inicializando...")


def speak(text):
    """Adiciona texto na fila pra ser falado. Non-blocking."""
    if not _tts_running:
        return
    
    if text and text.strip():
        _tts_queue.put(text)


def stop_speaking():
    """Para qualquer fala em andamento e limpa a fila."""
    while not _tts_queue.empty():
        try:
            _tts_queue.get_nowait()
        except queue.Empty:
            break
    try:
        import sounddevice as sd
        sd.stop()
    except Exception:
        pass


def shutdown_tts():
    """Encerra o TTS completamente."""
    global _tts_running
    _tts_running = False
    _tts_queue.put(None)
    if _tts_thread and _tts_thread.is_alive():
        _tts_thread.join(timeout=5)
    print("[NILA TTS] Desligado.")


def is_tts_available():
    """Verifica se algum backend TTS esta disponivel."""
    try:
        from omnivoice import OmniVoice
        return True
    except ImportError:
        pass
    try:
        import pyttsx3
        return True
    except ImportError:
        pass
    return False


def is_speaking():
    """Retorna True se houver texto na fila ou audio sendo reproduzido no momento."""
    global _tts_queue, _is_currently_playing, _tts_running
    if not _tts_running:
        return False
    return not _tts_queue.empty() or _is_currently_playing


def get_tts_backend_name():
    """Retorna o nome do backend que sera usado."""
    try:
        from omnivoice import OmniVoice
        return "OmniVoice"
    except ImportError:
        pass
    try:
        import pyttsx3
        return "pyttsx3 (fallback)"
    except ImportError:
        pass
    return "Nenhum"


def generate_audio_file(text, output_path=None):
    """Gera audio de fala e salva em arquivo WAV.
    Usado pelo WhatsApp bot pra enviar audio.
    Inicializa o modelo se necessario (sincrono, bloqueia ate terminar).
    Retorna o caminho do arquivo ou None se falhou.
    """
    global _tts_model, _tts_backend
    
    print(f"[NILA TTS] generate_audio_file chamado com texto ({len(text)} chars): '{text[:80]}...'")
    
    clean = _clean_for_speech(text)
    if not clean:
        print("[NILA TTS] ERRO: Texto ficou vazio apos limpeza!")
        return None
    
    print(f"[NILA TTS] Texto limpo ({len(clean)} chars): '{clean[:80]}...'")
    
    if output_path is None:
        output_path = os.path.join(_TEMP_DIR, f"wa_tts_{int(time.time())}.wav")
    
    # Le config pra montar instruct do OmniVoice
    config = {}
    try:
        if os.path.exists(_CONFIG_FILE):
            with open(_CONFIG_FILE, "r", encoding="utf-8") as f:
                config = json.load(f)
    except Exception:
        pass
    
    # Monta instruct a partir do config
    ov_gender = config.get("omnivoice_gender", "female")
    ov_age    = config.get("omnivoice_age", "adult")
    ov_accent = config.get("omnivoice_accent", "portuguese accent")
    ov_pitch  = config.get("omnivoice_pitch", "")
    ov_style  = config.get("omnivoice_style", "")
    
    instruct_parts = [ov_gender]
    if ov_age:    instruct_parts.append(ov_age)
    if ov_accent: instruct_parts.append(ov_accent)
    if ov_pitch:  instruct_parts.append(ov_pitch)
    if ov_style:  instruct_parts.append(ov_style)
    omni_instruct = ", ".join(instruct_parts)
    
    # Se o modelo nao esta carregado, carrega agora (modo sincrono)
    if _tts_model is None:
        print(f"[NILA TTS] Modelo nao carregado, iniciando carregamento sincrono...")
        os.environ["HF_HUB_DISABLE_XET"] = "1"
        os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
        
        preferred_backend = config.get("tts_backend", "omnivoice")
        print(f"[NILA TTS] Backend preferido: {preferred_backend}")
            
        # Try preferred first
        if preferred_backend == "kokoro":
            _tts_model = _init_kokoro()
            if _tts_model is not None: _tts_backend = "kokoro"
        elif preferred_backend == "omnivoice":
            _tts_model = _init_omnivoice()
            if _tts_model is not None: _tts_backend = "omnivoice"
            
        # Fallbacks
        if _tts_backend is None and preferred_backend != "kokoro":
            print("[NILA TTS] Tentando Kokoro como fallback...")
            _tts_model = _init_kokoro()
            if _tts_model is not None: _tts_backend = "kokoro"
        if _tts_backend is None and preferred_backend != "omnivoice":
            print("[NILA TTS] Tentando OmniVoice como fallback...")
            _tts_model = _init_omnivoice()
            if _tts_model is not None: _tts_backend = "omnivoice"
        if _tts_backend is None:
            print("[NILA TTS] Tentando pyttsx3 como ultimo fallback...")
            _tts_model = _init_pyttsx3_fallback()
            if _tts_model is not None: _tts_backend = "pyttsx3"

        if _tts_backend is None:
            print("[NILA TTS] ERRO FATAL: Nenhum TTS disponivel para WhatsApp!")
            return None
        
        print(f"[NILA TTS] Backend carregado: {_tts_backend}")
    else:
        print(f"[NILA TTS] Modelo ja carregado: {_tts_backend}")
    
    # Gera o audio
    try:
        if _tts_backend == "omnivoice":
            print(f"[NILA TTS] Gerando com OmniVoice (instruct: '{omni_instruct}')...")
            t0 = time.time()
            audio_list = _tts_model.generate(text=clean, instruct=omni_instruct)
            gen_time = time.time() - t0
            print(f"[NILA TTS] OmniVoice gerou em {gen_time:.1f}s")
            
            if audio_list and len(audio_list) > 0:
                audio = audio_list[0]
                if isinstance(audio, np.ndarray) and len(audio) > 0:
                    max_val = np.max(np.abs(audio))
                    if max_val > 0: audio = audio / max_val * 0.95
                    audio_int16 = (audio * 32767).astype(np.int16)
                    from scipy.io.wavfile import write as wav_write
                    wav_write(output_path, _OMNIVOICE_SR, audio_int16)
                    duration = len(audio) / _OMNIVOICE_SR
                    print(f"[NILA TTS] WAV salvo: {output_path} ({duration:.1f}s, {os.path.getsize(output_path)} bytes)")
                    return output_path
                else:
                    print(f"[NILA TTS] ERRO: audio nao e ndarray valido (type={type(audio)})")
            else:
                print(f"[NILA TTS] ERRO: OmniVoice retornou lista vazia! audio_list={audio_list}")
        
        elif _tts_backend == "kokoro":
            print(f"[NILA TTS] Gerando com Kokoro...")
            t0 = time.time()
            generator = _tts_model(clean, voice="pf_dora", speed=1.0, split_pattern=r'\n+')
            audio_chunks = []
            for chunk in generator:
                graphemes, phonemes, audio = chunk
                if hasattr(audio, 'cpu'):
                    audio = audio.cpu().numpy()
                elif hasattr(audio, 'numpy'):
                    audio = audio.numpy()
                    
                if isinstance(audio, np.ndarray) and len(audio) > 0:
                    audio_chunks.append(audio)
            
            if audio_chunks:
                full_audio = np.concatenate(audio_chunks)
                max_val = np.max(np.abs(full_audio))
                if max_val > 0: full_audio = full_audio / max_val * 0.95
                audio_int16 = (full_audio * 32767).astype(np.int16)
                from scipy.io.wavfile import write as wav_write
                wav_write(output_path, 24000, audio_int16)
                duration = len(full_audio) / 24000
                print(f"[NILA TTS] WAV salvo (Kokoro): {output_path} ({duration:.1f}s, {os.path.getsize(output_path)} bytes)")
                return output_path
            else:
                print("[NILA TTS] ERRO: Kokoro nao gerou nenhum chunk de audio!")
            
        elif _tts_backend == "pyttsx3":
            print(f"[NILA TTS] Gerando com pyttsx3...")
            _tts_model.save_to_file(clean, output_path)
            _tts_model.runAndWait()
            
            if os.path.exists(output_path) and os.path.getsize(output_path) > 100:
                print(f"[NILA TTS] WAV salvo (pyttsx3): {output_path} ({os.path.getsize(output_path)} bytes)")
                return output_path
            else:
                print("[NILA TTS] ERRO: pyttsx3 nao gerou arquivo valido!")
        
        else:
            print(f"[NILA TTS] ERRO: Backend desconhecido: {_tts_backend}")
                
    except Exception as e:
        err_msg = str(e).encode('ascii', 'replace').decode('ascii')
        print(f"[NILA TTS] ERRO ao gerar audio: {err_msg[:300]}")
        import traceback
        traceback.print_exc()
    
    print("[NILA TTS] generate_audio_file retornando None (falha)")
    return None
