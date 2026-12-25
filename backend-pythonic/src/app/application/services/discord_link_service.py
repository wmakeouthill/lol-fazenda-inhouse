"""
Quem grava vínculo Discord-LoL, num lugar só (D2, E176, E180, E181, E187, E197, E234).

Só vale o vínculo confirmado pelo app (`verified`); o que o bot grava é um pedido. É um LoL
por Discord e um Discord por LoL, e ninguém tira o vínculo confirmado de outra pessoa.
"""

from app.domain.entities.discord_lol_link import DiscordLolLink
from app.domain.exceptions import DiscordLinkRefused
from app.domain.names import normalize_identity, parse_riot_id
from app.domain.repositories.discord_lol_link_repository import DiscordLolLinkRepository


async def save_link(
    repo: DiscordLolLinkRepository,
    discord_id: str,
    discord_username: str,
    summoner_name: str,
    *,
    confirmed: bool,
    replace: bool = False,
) -> tuple[str, str]:
    """
    Grava o pedido do bot ou a confirmação do app, sem confirmar a transação.

    `replace` é o dono do Discord pedindo para trocar (/alterar).
    Devolve o que foi feito ("created", "updated" ou "unchanged") e o nome gravado.
    """
    try:
        game_name, tag_line = parse_riot_id(summoner_name)  # sem a tag não há conta certa (E312)
    except ValueError as error:
        raise DiscordLinkRefused(str(error)) from error
    full_name = f"{game_name}#{tag_line}"
    await repo.lock_writes()

    others = [
        link for link in await repo.active_by_summoner(full_name) if link.discord_id != discord_id
    ]
    if any(link.verified for link in others):
        raise DiscordLinkRefused(
            f"A conta {full_name} já está vinculada a outro Discord. Quem vinculou usa "
            "/desvincular lá, ou peça a um administrador."
        )

    mine = await repo.get_by_discord_id(discord_id)
    same = bool(
        mine
        and mine.active
        and normalize_identity(mine.summoner_name) == normalize_identity(full_name)
    )
    if mine and mine.active and mine.verified:
        if same:
            if not confirmed:
                raise DiscordLinkRefused(f"Este Discord já está vinculado a {mine.summoner_name}.")
            return "unchanged", str(mine.summoner_name)
        if not replace:
            raise DiscordLinkRefused(
                f"Este Discord já está vinculado a {mine.summoner_name}. "
                "Para trocar, use /desvincular ou /alterar no Discord."
            )

    if confirmed:
        for link in others:  # pedidos de quem não confirmou
            link.active = False

    link = mine or DiscordLolLink(discord_id=discord_id, region="br1")
    link.discord_username = discord_username
    link.game_name = game_name
    link.tag_line = tag_line
    link.summoner_name = full_name
    link.verified = confirmed
    link.active = True
    if mine:
        await repo.update(link)
        return "updated", full_name
    await repo.add(link)
    return "created", full_name


async def team_discord_ids(
    repo: DiscordLolLinkRepository, match
) -> tuple[list[str], list[str], list[str]]:
    """Os Discords confirmados de cada time (azul, vermelho) e quem não tem vínculo."""
    blue: list[str] = []
    red: list[str] = []
    missing: list[str] = []
    for ids, players in ((blue, match.team1_players), (red, match.team2_players)):
        for name in players:
            link = await repo.get_by_summoner_name(name)
            if link:
                ids.append(str(link.discord_id))
            else:
                missing.append(name)
    return blue, red, missing
