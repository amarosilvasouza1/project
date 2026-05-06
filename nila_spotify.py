"""
NILA SPOTIFY - Módulo de integração com o Spotify
Gerencia autenticação, reprodução e busca de músicas.
"""

import os
import json
import webbrowser
import threading
import spotipy
from spotipy.oauth2 import SpotifyOAuth

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

class SpotifyManager:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(SpotifyManager, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self.sp = None
        self.auth_manager = None
        self.config_path = os.path.join(BASE_DIR, "nila_config.json")
        self._initialized = True

    def _get_config(self):
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {}

    def is_configured(self):
        config = self._get_config()
        return bool(config.get("spotify_client_id") and config.get("spotify_client_secret"))

    def authenticate(self, cache_path=None):
        """Inicializa o cliente Spotify com OAuth."""
        config = self._get_config()
        client_id = config.get("spotify_client_id")
        client_secret = config.get("spotify_client_secret")
        redirect_uri = config.get("spotify_redirect_uri", "http://127.0.0.1:9090")

        if not client_id or not client_secret:
            return False, "Chaves do Spotify não configuradas."

        if cache_path is None:
            cache_path = os.path.join(BASE_DIR, ".spotify_cache")

        try:
            scope = (
                "user-read-playback-state "
                "user-modify-playback-state "
                "user-read-currently-playing "
                "user-library-read "
                "playlist-read-private"
            )

            self.auth_manager = SpotifyOAuth(
                client_id=client_id,
                client_secret=client_secret,
                redirect_uri=redirect_uri,
                scope=scope,
                cache_path=cache_path,
                open_browser=True
            )

            # Verifica se já temos token ou se precisa abrir browser
            token_info = self.auth_manager.get_cached_token()
            if not token_info:
                # Se não tem token, o spotipy vai tentar abrir o browser no primeiro uso
                # ou quando chamarmos get_access_token
                pass

            self.sp = spotipy.Spotify(auth_manager=self.auth_manager)
            return True, "Autenticado com sucesso."
        except Exception as e:
            return False, f"Erro na autenticação: {e}"

    def get_current_track(self):
        """Retorna info da música tocando agora."""
        if not self.sp:
            return None
        try:
            track = self.sp.current_user_playing_track()
            if track and track['is_playing']:
                item = track['item']
                artists = ", ".join([a['name'] for a in item['artists']])
                return f"{item['name']} - {artists}"
        except Exception:
            pass
        return None

    def _get_best_device(self):
        """Retorna o ID do melhor dispositivo disponível (Ativo > Computador > Primeiro)."""
        if not self.sp: return None
        try:
            devices = self.sp.devices()
            if not devices or not devices.get('devices'):
                return None
            
            dev_list = devices['devices']
            
            # 1. Tenta o que estiver ativo agora
            for d in dev_list:
                if d['is_active']:
                    return d['id']
            
            # 2. Tenta um que seja Computador
            for d in dev_list:
                if d['type'].lower() == 'computer':
                    return d['id']
            
            # 3. Fallback para o primeiro
            return dev_list[0]['id']
        except Exception:
            return None

    def play(self, search_query=None):
        """Toca música. Se query for enviada, busca e toca com inteligência."""
        if not self.sp:
            auth_ok, msg = self.authenticate()
            if not auth_ok: return msg

        try:
            device_id = self._get_best_device()
            if not device_id:
                return "Nenhum dispositivo Spotify ativo encontrado. Abra o Spotify no seu PC."

            if search_query:
                original_query = search_query.strip()
                target_type = 'track,artist,playlist'
                
                # Suporte a prefixos manuais
                if original_query.lower().startswith("artista:"):
                    target_type = 'artist'
                    search_query = original_query[8:].strip()
                elif original_query.lower().startswith("playlist:"):
                    target_type = 'playlist'
                    search_query = original_query[9:].strip()
                elif original_query.lower().startswith("musica:"):
                    target_type = 'track'
                    search_query = original_query[7:].strip()

                # Busca ampliada
                results = self.sp.search(q=search_query, limit=10, type=target_type)
                
                # 1. Se for busca genérica e houver um artista com MATCH EXATO, prioriza rádio do artista
                artists = results.get('artists', {}).get('items', [])
                if target_type == 'track,artist,playlist' and artists:
                    for artist in artists:
                        if artist['name'].lower() == search_query.lower():
                            self.sp.start_playback(device_id=device_id, context_uri=artist['uri'])
                            return f"Iniciando rádio do artista: {artist['name']}"

                # 2. Prioridade de Playlists (se solicitado ou se houver match forte no nome)
                playlists = results.get('playlists', {}).get('items', [])
                if playlists:
                    pl = playlists[0]
                    if "playlist" in original_query.lower() or target_type == 'playlist':
                        self.sp.start_playback(device_id=device_id, context_uri=pl['uri'])
                        return f"Tocando playlist: {pl['name']}"

                # 3. Prioridade de Faixas (Músicas)
                tracks = results.get('tracks', {}).get('items', [])
                if tracks:
                    track = tracks[0]
                    self.sp.start_playback(device_id=device_id, uris=[track['uri']])
                    artists_names = ", ".join([a['name'] for a in track['artists']])
                    return f"Tocando música: {track['name']} - {artists_names}"

                # 4. Fallback final
                if playlists:
                    pl = playlists[0]
                    self.sp.start_playback(device_id=device_id, context_uri=pl['uri'])
                    return f"Tocando playlist: {pl['name']}"

                if artists:
                    artist = artists[0]
                    self.sp.start_playback(device_id=device_id, context_uri=artist['uri'])
                    return f"Tocando rádio do artista: {artist['name']}"

                return f"Não encontrei '{search_query}' no Spotify."
            else:
                # Apenas continua o playback
                self.sp.start_playback(device_id=device_id)
                return "Continuando reprodução."
        except Exception as e:
            if "Premium" in str(e):
                return "Erro: O controle de reprodução exige Spotify Premium."
            return f"Erro ao tocar: {e}"

    def pause(self):
        """Pausa a música."""
        if not self.sp:
            auth_ok, msg = self.authenticate()
            if not auth_ok: return msg
        try:
            self.sp.pause_playback()
            return "Música pausada."
        except Exception as e:
            return f"Erro ao pausar: {e}"

    def next_track(self):
        """Pula para a próxima música."""
        if not self.sp:
            auth_ok, msg = self.authenticate()
            if not auth_ok: return msg
        try:
            self.sp.next_track()
            return "Próxima música."
        except Exception as e:
            return f"Erro ao pular: {e}"

    def previous_track(self):
        """Volta para a música anterior."""
        if not self.sp:
            auth_ok, msg = self.authenticate()
            if not auth_ok: return msg
        try:
            self.sp.previous_track()
            return "Música anterior."
        except Exception as e:
            return f"Erro ao voltar: {e}"

    def set_volume(self, volume_percent):
        """Define o volume (0-100)."""
        if not self.sp:
            auth_ok, msg = self.authenticate()
            if not auth_ok: return msg
        try:
            device_id = self._get_best_device()
            # Garante que está entre 0 e 100
            vol = max(0, min(100, int(volume_percent)))
            self.sp.volume(vol, device_id=device_id)
            return f"Volume definido para {vol}%."
        except Exception as e:
            return f"Erro ao ajustar volume: {e}"

    def search_and_format(self, query):
        """Busca músicas e retorna uma string formatada."""
        if not self.sp: return "Spotify não conectado."
        try:
            results = self.sp.search(q=query, limit=3, type='track')
            tracks = results['tracks']['items']
            if not tracks:
                return f"Nenhuma música encontrada para '{query}'."
            
            lines = [f"Resultados para '{query}':"]
            for i, t in enumerate(tracks):
                artists = ", ".join([a['name'] for a in t['artists']])
                lines.append(f"{i+1}. {t['name']} - {artists}")
            return "\n".join(lines)
        except Exception as e:
            return f"Erro na busca: {e}"

# Singleton global
spotify_manager = SpotifyManager()
