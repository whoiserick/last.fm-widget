"""
Bot do Discord para gerenciar o widget v2 com stats da Last.fm.

Comandos:
  /widget setup <lastfm_username>  -> vincula sua conta da Last.fm e te manda
                                       autorizar a Application no Discord
  /widget refresh                  -> força a atualização do seu widget agora

Além disso roda um loop em background que atualiza o widget de todo mundo
que já autorizou, a cada REFRESH_INTERVAL_MINUTES minutos.
"""

from __future__ import annotations

import logging
import os

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv

import db
import lastfm

load_dotenv()

DISCORD_BOT_TOKEN = os.environ["DISCORD_BOT_TOKEN"]
DISCORD_CLIENT_ID = os.environ["DISCORD_CLIENT_ID"]
LASTFM_API_KEY = os.environ["LASTFM_API_KEY"]
DISCORD_REDIRECT_URI = os.environ.get("DISCORD_REDIRECT_URI", "https://discord.com")
REFRESH_INTERVAL_MINUTES = int(os.environ.get("REFRESH_INTERVAL_MINUTES", "10"))

DISCORD_API_BASE = "https://discord.com/api/v9"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("bot")

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)

widget_group = app_commands.Group(name="widget", description="Comandos do widget da Last.fm")


def build_authorize_url() -> str:
    return (
        "https://discord.com/oauth2/authorize"
        f"?client_id={DISCORD_CLIENT_ID}"
        "&response_type=code"
        f"&redirect_uri={DISCORD_REDIRECT_URI}"
        "&scope=openid+sdk.social_layer"
    )


async def push_widget_update(discord_id: str, lastfm_username: str) -> None:
    """Busca os dados na Last.fm e manda o PATCH pro Discord pra esse usuário."""
    stats = await lastfm.fetch_user_stats(LASTFM_API_KEY, lastfm_username)
    payload = lastfm.build_widget_payload(stats)

    url = f"{DISCORD_API_BASE}/applications/{DISCORD_CLIENT_ID}/users/{discord_id}/identities/0/profile"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bot {DISCORD_BOT_TOKEN}",
        "User-Agent": "DiscordBot (https://github.com, 1.0.0)",
    }

    async with aiohttp.ClientSession() as session:
        async with session.patch(url, json=payload, headers=headers) as resp:
            if resp.status not in (200, 204):
                body = await resp.text()
                raise RuntimeError(f"Discord retornou {resp.status}: {body}")


@widget_group.command(name="setup", description="Vincule sua conta da Last.fm ao widget")
@app_commands.describe(lastfm_username="Seu nome de usuário na Last.fm")
async def widget_setup(interaction: discord.Interaction, lastfm_username: str):
    await interaction.response.defer(ephemeral=True)

    # Confirma que o usuário existe na Last.fm antes de salvar
    try:
        await lastfm.fetch_user_stats(LASTFM_API_KEY, lastfm_username)
    except lastfm.LastFMError as e:
        await interaction.followup.send(
            f"Não consegui encontrar o usuário `{lastfm_username}` na Last.fm. Erro: {e}",
            ephemeral=True,
        )
        return

    db.upsert_link(str(interaction.user.id), lastfm_username)

    authorize_url = build_authorize_url()

    view = discord.ui.View()
    view.add_item(
        discord.ui.Button(label="Autorizar no Discord", style=discord.ButtonStyle.link, url=authorize_url)
    )

    await interaction.followup.send(
        "Conta da Last.fm vinculada! Agora clique no botão abaixo pra autorizar "
        "a Application a atualizar seu widget.\n\n"
        "-# A tela de autorização vai mostrar várias permissões — isso é normal, "
        "são as permissões necessárias pro sistema de widgets funcionar. "
        "O bot não guarda nem usa nada disso além de atualizar o widget.\n\n"
        "Depois de autorizar, rode `/widget refresh` pra atualizar o widget pela primeira vez.",
        view=view,
        ephemeral=True,
    )


@widget_group.command(name="refresh", description="Atualize seu widget da Last.fm agora")
async def widget_refresh(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)

    discord_id = str(interaction.user.id)
    link = db.get_link(discord_id)

    if link is None:
        await interaction.followup.send(
            "Você ainda não vinculou sua conta da Last.fm. Use `/widget setup` primeiro.",
            ephemeral=True,
        )
        return

    lastfm_username, _ = link

    try:
        await push_widget_update(discord_id, lastfm_username)
    except lastfm.LastFMError as e:
        await interaction.followup.send(f"Erro ao buscar dados da Last.fm: {e}", ephemeral=True)
        return
    except RuntimeError as e:
        # Provavelmente o usuário ainda não autorizou a Application
        log.warning("Falha ao atualizar widget de %s: %s", discord_id, e)
        await interaction.followup.send(
            "Não consegui atualizar seu widget. Você já clicou em **Autorizar no Discord** "
            "depois do `/widget setup`? Se sim, tente de novo em alguns segundos.",
            ephemeral=True,
        )
        return

    # Se chegou até aqui sem erro, marca como autorizado pro loop automático pegar também
    db.mark_authorized(discord_id)

    await interaction.followup.send("Widget atualizado com sucesso! 🎶", ephemeral=True)


@tasks.loop(minutes=REFRESH_INTERVAL_MINUTES)
async def auto_refresh_loop():
    links = db.get_all_authorized_links()
    if not links:
        return

    log.info("Iniciando refresh automático para %d usuário(s)...", len(links))

    for discord_id, lastfm_username in links:
        try:
            await push_widget_update(discord_id, lastfm_username)
            log.info("Widget atualizado: discord_id=%s lastfm=%s", discord_id, lastfm_username)
        except Exception as e:
            # Não deixa um erro de um usuário travar o loop pra todo mundo
            log.warning("Falha ao atualizar discord_id=%s lastfm=%s: %s", discord_id, lastfm_username, e)


@bot.event
async def on_ready():
    db.init_db()
    bot.tree.add_command(widget_group)
    await bot.tree.sync()

    if not auto_refresh_loop.is_running():
        auto_refresh_loop.start()

    log.info("Bot conectado como %s (ID: %s)", bot.user, bot.user.id)
    log.info("Refresh automático configurado para cada %d minutos.", REFRESH_INTERVAL_MINUTES)


if __name__ == "__main__":
    bot.run(DISCORD_BOT_TOKEN)