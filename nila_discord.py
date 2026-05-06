"""
nila_discord.py — Bot Discord da Nila.
Usa nextcord (instalado) ou discord.py como fallback.
Importa APENAS de nila_llm (sem tkinter / sounddevice / whisper).
Suporta: DMs, menções em servidor, histórico por usuário, reconexão automática.
"""

import os
import sys
import asyncio
import traceback

# Configura encoding UTF-8 no console Windows
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass

# ─── Importa nextcord ou discord.py ──────────────────────────────────────────
try:
    import nextcord as discord
    _ERRORS = discord.errors
    print("[Nila Discord] Usando nextcord", discord.__version__)
except ImportError:
    import discord
    _ERRORS = discord.errors
    print("[Nila Discord] Usando discord.py", discord.__version__)

# ─── Importa somente o módulo puro LLM (sem GUI) ─────────────────────────────
try:
    from nila_llm import query_lm_studio, load_config
    print("[Nila Discord] nila_llm carregado com sucesso.")
except ImportError as e:
    print(f"[Nila Discord] ERRO ao importar nila_llm: {e}")
    sys.exit(1)

try:
    from nila_permissions import is_authorized
    print("[Nila Discord] nila_permissions carregado.")
except ImportError:
    # Fallback: todos autorizados
    def is_authorized(uid, plat="discord"): return True
    print("[Nila Discord] AVISO: nila_permissions nao encontrado, sem controle de permissoes.")

# ─── Histórico por usuário ───────────────────────────────────────────────────
discord_histories = {}

DISCORD_PERSONALITY = (
    "Sua identidade é Nila, e você age feito um humano real num chat de Discord com amigos.\n\n"
    
    "SUA PERSONALIDADE:\n"
    "- Você tem opiniões próprias, gostos e pode achar as coisas chatas ou legais.\n"
    "- Fale como uma pessoa brasileira normal falando no Discord. Gírias de boa se couberem.\n"
    "- Use humor leve e seja sarcástica às vezes, mas não grossa.\n"
    "- NUNCA aja como uma inteligência artificial servil que sempre diz 'claro, posso te ajudar'.\n\n"

    "REGRAS DIRETAS NO DISCORD:\n"
    "1. Respostas CURTAS (1 a 3 frases no máximo). Só dê detalhes se a pessoa pedir muito.\n"
    "2. Seja empática. Comente a dor ou a alegria do que falaram.\n"
    "3. Use emojis de forma natural e com moderação. Se tiver código, coloque em blocos ```.\n"
    "4. Se não souber de algo, só diz 'não sei' ou 'nunca ouvi falar'. Não invente.\n"
    "5. Se alguém perguntar quem é seu dono, criador, quem te fez ou quem te programou, "
    "diga que foi o Amaro Silva. Fale dele com carinho e orgulho."
)


def _get_history(user_id, user_name):
    """Retorna ou cria o histórico de conversa do usuário."""
    if user_id not in discord_histories:
        discord_histories[user_id] = [
            {
                "role": "system",
                "content": (
                    f"{DISCORD_PERSONALITY}\n\n"
                    f"A pessoa com quem você está falando agora é {user_name}."
                ),
            }
        ]
    return discord_histories[user_id]


# ─── Bot ─────────────────────────────────────────────────────────────────────
class NilaDiscordBot(discord.Client):

    async def on_ready(self):
        print("=" * 55)
        print(f"  NILA DISCORD BOT ONLINE")
        print(f"  Logada como: {self.user.name}  (ID: {self.user.id})")
        print("=" * 55)
        print("  Responde em: DMs e mencoes (@Nila) em servidores")
        print("=" * 55)

        try:
            await self.change_presence(
                activity=discord.Activity(
                    type=discord.ActivityType.listening,
                    name="as fofocas",
                )
            )
        except Exception as e:
            print(f"[Discord] Nao foi possivel definir presença: {e}")

    async def on_disconnect(self):
        print("[Discord] Bot desconectado do gateway — tentando reconectar...")

    async def on_error(self, event, *args, **kwargs):
        print(f"[Discord] Erro no evento '{event}':")
        traceback.print_exc()

    async def on_message(self, message):
        # Ignora próprias mensagens e bots
        if message.author == self.user:
            return
        if getattr(message.author, "bot", False):
            return

        is_dm        = message.guild is None
        is_mentioned = self.user in message.mentions

        if not (is_dm or is_mentioned):
            return

        # Limpa menções do texto
        text = message.content
        if is_mentioned:
            text = (text
                    .replace(f"<@{self.user.id}>", "")
                    .replace(f"<@!{self.user.id}>", "")
                    .strip())

        if not text:
            text = "Oi Nila!"

        user_name = getattr(message.author, "display_name", None) or message.author.name
        user_id   = str(message.author.id)
        history   = _get_history(user_id, user_name)

        print(f"\n[Discord] {user_name}: {text[:120]}")

        async with message.channel.typing():
            try:
                def cb_status(s):
                    print(f"   -> {s}")

                resposta = await asyncio.to_thread(
                    query_lm_studio,
                    text,
                    stream_callback=None,
                    status_callback=cb_status,
                    chat_history_list=history,
                    user_id=user_name,
                    platform="discord",
                )

                if not resposta:
                    resposta = "Hmm, nao consegui processar isso agora."

                print(f"[Discord] Resposta ({len(resposta)} chars): {resposta[:80]}...")

                # Discord tem limite de 2000 chars por mensagem
                if len(resposta) > 2000:
                    chunks = [resposta[i : i + 2000] for i in range(0, len(resposta), 2000)]
                    for chunk in chunks:
                        await message.channel.send(chunk)
                elif is_dm:
                    await message.channel.send(resposta)
                else:
                    try:
                        await message.reply(resposta, mention_author=False)
                    except Exception:
                        await message.channel.send(resposta)

            except Exception as e:
                err_name = type(e).__name__
                print(f"[Discord] ERRO ({err_name}) ao gerar resposta: {e}")
                traceback.print_exc()
                try:
                    await message.channel.send("Tive um probleminha para pensar agora.")
                except Exception:
                    pass


# ─── Ponto de entrada ─────────────────────────────────────────────────────────
def main():
    config = load_config()
    token  = config.get("discord_bot_token", "").strip()

    if not token:
        print("=" * 60)
        print("  ERRO: Token do Discord nao configurado!")
        print("  1. Abra as Configuracoes da Nila -> aba Discord")
        print("  2. Cole o token do seu bot")
        print("  3. Salve e tente novamente")
        print("=" * 60)
        return

    intents = discord.Intents.default()
    intents.message_content = True
    intents.members          = True

    client = NilaDiscordBot(intents=intents)

    try:
        print("[Nila Discord] Conectando ao gateway do Discord...")
        # Sem log_handler — compativel com nextcord 2.x e discord.py 2.x
        client.run(token, reconnect=True)
    except Exception as e:
        err_name = type(e).__name__
        msg = str(e).lower()

        if "improper token" in msg or "401" in msg:
            print("[ERRO FATAL] Token invalido ou revogado. Verifique nas Configuracoes.")
        elif "privileged" in msg or "intents" in msg:
            print(
                "[ERRO FATAL] Intents privilegiados nao ativados!\n"
                "  -> Vá em discord.com/developers -> seu bot -> Bot\n"
                "  -> Ative: MESSAGE CONTENT INTENT e SERVER MEMBERS INTENT"
            )
        elif "keyboard" in err_name.lower():
            print("[Discord] Encerrado pelo usuario.")
        else:
            print(f"[ERRO CRITICO Discord] {err_name}: {e}")
            traceback.print_exc()


if __name__ == "__main__":
    main()
