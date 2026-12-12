"""
Funções para buscar dados do usuário na Last.fm API e transformar isso
no payload que o Discord espera para o widget v2.
"""

from __future__ import annotations

import logging

import aiohttp

LASTFM_BASE_URL = "http://ws.audioscrobbler.com/2.0/"

log = logging.getLogger("lastfm")


class LastFMError(Exception):
    """Erro genérico ao consultar a Last.fm (usuário não existe, API fora do ar, etc)."""


async def _lastfm_request(session: aiohttp.ClientSession, api_key: str, method: str, **params) -> dict:
    query = {
        "method": method,
        "api_key": api_key,
        "format": "json",
        **params,
    }
    async with session.get(LASTFM_BASE_URL, params=query) as resp:
        data = await resp.json()
        if "error" in data:
            raise LastFMError(data.get("message", f"Erro desconhecido da Last.fm ({method})"))
        return data


async def fetch_user_stats(api_key: str, lastfm_username: str) -> dict:
    """
    Busca todos os dados necessários pro widget de um usuário da Last.fm.
    Faz as chamadas em paralelo pra não demorar muito.
    """
    async with aiohttp.ClientSession() as session:
        info_data = await _lastfm_request(
            session, api_key, "user.getinfo", user=lastfm_username
        )
        loved_data = await _lastfm_request(
            session, api_key, "user.getlovedtracks", user=lastfm_username, limit=1
        )
        recent_data = await _lastfm_request(
            session, api_key, "user.getrecenttracks", user=lastfm_username, limit=1
        )
        artists_data = await _lastfm_request(
            session, api_key, "library.getartists", user=lastfm_username, limit=1
        )

    user_info = info_data["user"]
    scrobbles = int(user_info.get("playcount", 0))

    loved_total = int(loved_data.get("lovedtracks", {}).get("@attr", {}).get("total", 0))

    artists_total = int(
        artists_data.get("artists", {}).get("@attr", {}).get("total", 0)
    )

    recent_tracks = recent_data.get("recenttracks", {}).get("track", [])
    recent_track_text = "Nenhuma scrobble ainda"
    recent_track_image = None
    now_playing = False

    if recent_tracks:
        # A API retorna uma lista normalmente, mas se limit=1 e só tiver
        # 1 resultado pode vir como dict direto. Normaliza pra lista.
        if isinstance(recent_tracks, dict):
            recent_tracks = [recent_tracks]

        track = recent_tracks[0]
        artist_name = track.get("artist", {}).get("#text", "Desconhecido")
        track_name = track.get("name", "Desconhecido")
        recent_track_text = f"{artist_name} — {track_name}"

        now_playing = track.get("@attr", {}).get("nowplaying") == "true"

        images = track.get("image", [])
        # A Last.fm retorna várias resoluções, pega a maior (geralmente a última)
        if images:
            recent_track_image = images[-1].get("#text") or None

    return {
        "username": user_info.get("name", lastfm_username),
        "scrobbles": scrobbles,
        "artists": artists_total,
        "loved_tracks": loved_total,
        "recent_track": recent_track_text,
        "recent_track_image": recent_track_image,
        "now_playing": now_playing,
    }


def build_widget_payload(stats: dict) -> dict:
    """
    Monta o payload no formato que o Discord espera pro PATCH de
    /applications/{id}/users/{id}/identities/0/profile
    Tipos: 1 = string, 2 = number, 3 = imagem/asset
    """
    dynamic_data = [
        {"type": 1, "name": "username", "value": f"@{stats['username']}"},
        {"type": 2, "name": "scrobbles", "value": stats["scrobbles"]},
        {"type": 2, "name": "artists", "value": stats["artists"]},
        {"type": 2, "name": "loved_tracks", "value": stats["loved_tracks"]},
        {
            "type": 1,
            "name": "recent_track",
            "value": ("▶ Tocando agora: " if stats["now_playing"] else "Última scrobble: ")
            + stats["recent_track"],
        },
    ]

    if stats.get("recent_track_image"):
        dynamic_data.append(
            {
                "type": 3,
                "name": "track_art",
                "value": {"url": stats["recent_track_image"]},
            }
        )

    return {
        "username": stats["username"],
        "data": {"dynamic": dynamic_data},
    }