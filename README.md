# Nila AI Assistant

Um assistente de IA pessoal com integração ao WhatsApp, Discord, Spotify e TTS.

## Instalação

### Pré-requisitos
- Python 3.8 ou superior
- Conta no OpenRouter (para LLM)
- Aplicativo no Spotify (para integração)
- Bot no Discord (para integração)

### Passos de Instalação

1. Clone o repositório:
   ```
   git clone https://github.com/amarosilvasouza1/project.git
   cd project
   ```

2. Instale as dependências:
   ```
   pip install -r requirements.txt
   ```

3. Configure as chaves de API no `nila_config.json`:
   - Substitua `YOUR_OPENROUTER_API_KEY_HERE` pela sua chave do OpenRouter
   - Substitua `YOUR_SPOTIFY_CLIENT_ID_HERE` e `YOUR_SPOTIFY_CLIENT_SECRET_HERE` pelas credenciais do Spotify
   - Substitua `YOUR_DISCORD_BOT_TOKEN_HERE` pelo token do seu bot Discord

4. Execute o assistente:
   ```
   python nila_app.py
   ```

## Funcionalidades
- Chat via WhatsApp
- Integração com Discord
- Controle do Spotify
- Text-to-Speech (TTS)
- Reconhecimento de voz via Whisper

## Configuração
Edite o arquivo `nila_config.json` para ajustar dispositivos de áudio, modelos de IA, etc.

## Licença
Este projeto é de código aberto. Use por sua conta e risco.