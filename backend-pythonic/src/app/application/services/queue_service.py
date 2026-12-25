"""
Queue Service

Serviço de gerenciamento da fila de jogadores.
Equivalente simplificado do QueueManagementService do Java.
"""

import itertools
import time
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional

from app.domain.bots import BOT_NAME_PREFIX, is_system_bot
from app.domain.entities.player import Player
from app.domain.entities.queue_player import QueuePlayer
from app.domain.enums.lane import Lane
from app.domain.enums.player_state import PlayerState
from app.domain.names import clean_name, normalize_identity
from app.domain.exceptions import (
    PlayerAlreadyInQueueError,
    PlayerBusyError,
    DiscordLinkRequiredError,
    DiscordVoiceRequiredError,
    PlayerNotFoundError,
    PlayerNotInQueueError,
)
from app.domain.repositories.discord_lol_link_repository import DiscordLolLinkRepository
from app.domain.repositories.player_repository import PlayerRepository
from app.domain.repositories.queue_player_repository import QueuePlayerRepository
from app.domain.schemas.queue_schema import (
    JoinQueueRequest,
    QueuePlayerResponse,
    QueueStateResponse,
    QueueStatus,
)
from app.infrastructure.cache.concurrency import DistributedLock, event_bus
from app.infrastructure.cache.memory_store import memory_store
from sqlalchemy.exc import IntegrityError


ABSENCE_LIMIT = 60.0  # quem sai do canal de voz tem este tempo para voltar (D3)
_now = time.monotonic
# fora do canal desde quando, por pessoa. Só em memória: religou, a conta recomeça
_absent_since: dict[str, float] = {}
_retratos = itertools.count(1)
_publicado: Optional[QueueStateResponse] = None  # o mais novo que já saiu


class QueueService:
    """
    Serviço de gerenciamento da fila.
    
    Responsável por:
    - Entrada/saída de jogadores na fila
    - Verificação de elegibilidade
    - Estado da fila
    - Matchmaking trigger
    """
    
    # Configurações
    PLAYERS_FOR_MATCH = 10
    MAX_QUEUE_TIME_MINUTES = 120
    BOT_COUNTER_KEY = "queue_bot_counter"
    
    def __init__(
        self,
        player_repo: PlayerRepository,
        queue_repo: QueuePlayerRepository,
        discord_link_repo: DiscordLolLinkRepository | None = None,
        link_required: Callable[[], Awaitable[bool]] | None = None,
        in_channel: Callable[[str], bool | None] | None = None,
    ):
        self._player_repo = player_repo
        self._queue_repo = queue_repo
        self._discord_link_repo = discord_link_repo
        self._link_required = link_required  # sem ela, o vínculo é sempre exigido
        self._in_channel = in_channel  # sem ela, a presença nunca se confirma
    
    async def join_queue(
        self,
        request: JoinQueueRequest,
        require_discord: bool = True,
    ) -> QueuePlayerResponse:
        """
        Adiciona jogador à fila.
        
        Validações (banco de dados como fonte de verdade):
        - Jogador deve existir
        - Jogador não pode estar em outra partida
        - Jogador não pode estar já na fila (apenas ativos)
        - Limpa estados inconsistentes automaticamente
        
        Returns:
            Dados do jogador na fila
            
        Raises:
            PlayerNotFoundError: Jogador não existe
            PlayerBusyError: Jogador em partida/draft
            PlayerAlreadyInQueueError: Já está na fila
        """
        request.summoner_name = clean_name(request.summoner_name)
        # uma trava para o processo todo: o serviço é recriado a cada pedido
        async with DistributedLock("queue").acquire():
            # antes de tocar na sessão do pedido: com as duas abertas, 15 entradas juntas
            # esgotam o pool
            current_match = await self._find_current_match(request.summoner_name)

            # Limpeza proativa: remove qualquer entrada inativa antes de validar
            queue_entry_inactive = await self._queue_repo.get_by_summoner_name(
                request.summoner_name, 
                active_only=False
            )
            if queue_entry_inactive and not queue_entry_inactive.active:
                await self._queue_repo.delete(queue_entry_inactive.id)
            
            player = await self._get_or_create_player(request)
            await self._ensure_player_available(player, request.summoner_name, current_match)
            
            # Validação final: verifica se está na fila (apenas ativos)
            await self._ensure_not_in_queue(request.summoner_name)

            # a regra do vínculo mora aqui: nenhum caminho de entrada decide por conta própria
            if require_discord and await self._discord_rule():
                self._require_channel(await self._validate_discord_link(request.summoner_name))

            custom_lp, custom_mmr = self._build_queue_rating_snapshot(player)
            
            # Cria entrada na fila
            queue_player = QueuePlayer(
                summoner_name=request.summoner_name,
                custom_session_id=request.custom_session_id,
                custom_lp=custom_lp,
                custom_mmr=custom_mmr,
                primary_lane=request.primary_lane.value,
                secondary_lane=request.secondary_lane.value,
                active=True,  # Garante que está ativo
            )
            
            # Salva na fila
            try:
                saved = await self._queue_repo.add(queue_player)
            except IntegrityError as exc:  # outro pedido da mesma pessoa gravou primeiro
                raise PlayerAlreadyInQueueError(request.summoner_name) from exc
            
            # Atualiza estado do jogador
            await self._player_repo.update_state(
                request.summoner_name,
                PlayerState.IN_QUEUE,
            )
            # grava antes de soltar a trava: o próximo pedido precisa enxergar
            await self._queue_repo.commit()

            return QueuePlayerResponse(
                summoner_name=saved.summoner_name,
                primary_lane=saved.primary_lane_enum,
                secondary_lane=saved.secondary_lane_enum,
                fill=saved.is_fill,
                joined_at=saved.join_time,
                wait_time_seconds=saved.wait_time_seconds,
                custom_session_id=saved.custom_session_id,
            )

    async def _get_or_create_player(self, request: JoinQueueRequest) -> Player:
        player = await self._player_repo.get_by_summoner_name(request.summoner_name)
        if player:
            return player

        try:
            player = Player(
                summoner_name=request.summoner_name,
                region=request.region,
                state=PlayerState.IDLE.value,
            )
            player = await self._player_repo.add(player)
        except IntegrityError:
            player = await self._player_repo.get_by_summoner_name(request.summoner_name)

        if not player:
            raise PlayerNotFoundError(request.summoner_name)

        return player

    async def _find_current_match(self, summoner_name: str):
        from app.infrastructure.database.session import AsyncSessionLocal
        from app.infrastructure.repositories.match_repository_impl import (
            SQLAlchemyMatchRepository,
        )

        async with AsyncSessionLocal() as session:
            return await SQLAlchemyMatchRepository(session).get_current_match_for_player(
                summoner_name
            )

    async def _ensure_player_available(
        self, player: Player, summoner_name: str, current_match
    ) -> None:
        """
        Garante que o jogador está disponível para entrar na fila.
        
        Valida usando o banco de dados como fonte de verdade:
        1. Verifica se está realmente na fila (active=True)
        2. Verifica se tem partida em andamento
        3. Limpa estados inconsistentes automaticamente
        """
        # a partida ativa vale mais que o estado gravado no jogador
        if current_match:
            raise PlayerBusyError(summoner_name, player.state)

        # Estados válidos que permitem entrar na fila
        if player.state in (PlayerState.IDLE.value, PlayerState.DISCONNECTED.value):
            # Verifica se há registros inativos na fila e limpa
            queue_entry = await self._queue_repo.get_by_summoner_name(summoner_name, active_only=False)
            if queue_entry and not queue_entry.active:
                # Limpa registro inativo (garantir consistência)
                await self._queue_repo.delete(queue_entry.id)
            return

        # Verifica se está realmente na fila (apenas ativos)
        is_in_queue = await self._queue_repo.is_in_queue(summoner_name)
        
        # Se o estado diz que está na fila mas não está no banco (ativo), corrige
        if player.state == PlayerState.IN_QUEUE.value and not is_in_queue:
            # Limpa qualquer registro inativo que possa existir
            queue_entry = await self._queue_repo.get_by_summoner_name(summoner_name, active_only=False)
            if queue_entry:
                await self._queue_repo.delete(queue_entry.id)
            await self._player_repo.update_state(summoner_name, PlayerState.IDLE)
            return

        # Sem partida ativa, mas o estado diz que está ocupado: corrige
        await self._player_repo.update_state(summoner_name, PlayerState.IDLE)
        # Limpa qualquer entrada inativa na fila
        queue_entry = await self._queue_repo.get_by_summoner_name(summoner_name, active_only=False)
        if queue_entry and not queue_entry.active:
            await self._queue_repo.delete(queue_entry.id)

    async def _ensure_not_in_queue(self, summoner_name: str) -> None:
        if await self._queue_repo.is_in_queue(summoner_name):
            raise PlayerAlreadyInQueueError(summoner_name)

    async def _discord_rule(self) -> bool:
        return not self._link_required or await self._link_required()

    def _require_channel(self, discord_id: str) -> None:
        present = self._in_channel(discord_id) if self._in_channel else None
        if present is None:
            raise DiscordVoiceRequiredError(
                "O Discord está fora do ar. A entrada volta quando o Discord voltar."
            )
        if not present:
            raise DiscordVoiceRequiredError(
                "Você não está no canal de voz da fila. Entre no canal para entrar na fila."
            )

    async def _validate_discord_link(self, summoner_name: str) -> str:
        """
        Valida se jogador tem vínculo Discord ativo.
        """
        if not self._discord_link_repo:
            raise DiscordLinkRequiredError(summoner_name)

        link = await self._discord_link_repo.get_by_summoner_name(summoner_name)
        if not link or not link.active:
            raise DiscordLinkRequiredError(summoner_name)
        return str(link.discord_id)

    async def sweep_presence(self) -> tuple[list[dict[str, str]], set[str]]:
        """
        Quem saiu do canal ou desvinculou tem 60 s para voltar; depois sai da fila (D3, D6).

        Devolve quem saiu, com o motivo, e quem está nos 60 s, que não entra em partida (D5).
        Bot fora do ar: ninguém sai e a conta recomeça. Quem chama segura a trava da fila e
        confirma a transação.
        """
        removed: list[dict[str, str]] = []
        absent: dict[str, float] = {}
        away: set[str] = set()
        if await self._discord_rule() and self._in_channel:
            now = _now()
            for entry in await self._queue_repo.get_all_in_queue():
                name = entry.summoner_name
                if is_system_bot(name):  # só o sistema põe bot na fila
                    continue
                link = await self._discord_link_repo.get_by_summoner_name(name)
                # sem vínculo não há quem procurar: a resposta só diz se o Discord está no ar
                if self._in_channel(str(link.discord_id) if link else "") is not False:
                    continue
                key = normalize_identity(name)
                since = _absent_since.get(key, now)
                if now - since < ABSENCE_LIMIT:
                    absent[key] = since
                    away.add(name)
                    continue
                await self._queue_repo.remove_by_summoner_name(name)
                await self._player_repo.update_state(name, PlayerState.IDLE)
                removed.append(_removal(entry, "left_channel" if link else "unlinked"))
        _absent_since.clear()
        _absent_since.update(absent)
        return removed, away
    
    async def leave_queue(
        self,
        summoner_name: str,
        custom_session_id: str | None = None,
    ) -> bool:
        """
        Remove jogador da fila.
        
        Usa banco de dados como fonte de verdade:
        - Remove apenas se estiver realmente na fila (active=True)
        - Limpa estados inconsistentes automaticamente
        
        Returns:
            True se removido com sucesso
            
        Raises:
            PlayerNotInQueueError: Jogador não está na fila
        """
        summoner_name = clean_name(summoner_name)
        async with DistributedLock("queue").acquire():
            current_match = await self._find_current_match(summoner_name)

            # Verifica se está realmente na fila (apenas ativos)
            if not await self._queue_repo.is_in_queue(summoner_name):
                # Limpa qualquer registro inativo que possa existir
                queue_entry = await self._queue_repo.get_by_summoner_name(
                    summoner_name, 
                    active_only=False
                )
                if queue_entry and not queue_entry.active:
                    await self._queue_repo.delete(queue_entry.id)
                # Garante que o estado do jogador está correto (em partida, o dela vale)
                if not current_match:
                    await self._player_repo.update_state(summoner_name, PlayerState.IDLE)
                raise PlayerNotInQueueError(summoner_name)

            queue_entry = await self._queue_repo.get_by_summoner_name(
                summoner_name,
                active_only=True,
            )
            if (
                queue_entry
                and queue_entry.custom_session_id
                and queue_entry.custom_session_id != custom_session_id
            ):
                raise PlayerNotInQueueError(summoner_name)
            
            # Remove da fila (remove todos os registros, incluindo inativos para limpeza)
            await self._queue_repo.remove_by_summoner_name(summoner_name)
            
            # Atualiza estado do jogador
            await self._player_repo.update_state(
                summoner_name,
                PlayerState.IDLE,
            )
            await self._queue_repo.commit()

            return True
    
    async def get_queue_state(self) -> QueueStateResponse:
        """Retorna estado atual da fila."""
        # um retrato por vez: o número dele segue a ordem do que foi lido
        async with DistributedLock("queue:retrato").acquire():
            state = await self._read_queue_state()
            state._retrato = next(_retratos)
        return state

    async def _read_queue_state(self) -> QueueStateResponse:
        players = await self._queue_repo.get_all_in_queue()
        # o MMR mostrado é o do cadastro agora: o elo pode ter chegado depois da entrada (E230)
        registered = await self._player_repo.get_by_summoner_names(
            [p.summoner_name for p in players]
        )
        
        return QueueStateResponse(
            players=[
                QueuePlayerResponse(
                    summoner_name=p.summoner_name,
                    primary_lane=p.primary_lane_enum,
                    secondary_lane=p.secondary_lane_enum,
                    fill=p.is_fill,
                    custom_lp=int(p.custom_lp or 0),
                    custom_mmr=int(
                        next((mmr for mmr in (
                            getattr(registered.get(normalize_identity(p.summoner_name)), "custom_mmr", None),
                            p.custom_mmr,
                        ) if mmr is not None), 1200)
                    ),
                    joined_at=p.join_time,
                    wait_time_seconds=p.wait_time_seconds,
                    custom_session_id=p.custom_session_id,
                )
                for p in players
            ],
            total_players=len(players),
            players_needed=max(0, self.PLAYERS_FOR_MATCH - len(players)),
            status=self._calculate_status(len(players)),
            average_wait_time_seconds=int(
                await self._queue_repo.get_average_wait_time_seconds()
            ),
        )
    
    def _calculate_status(self, player_count: int) -> QueueStatus:
        """Calcula status da fila baseado no número de jogadores."""
        if player_count >= self.PLAYERS_FOR_MATCH:
            return QueueStatus.READY
        elif player_count >= self.PLAYERS_FOR_MATCH // 2:
            return QueueStatus.WAITING
        else:
            return QueueStatus.WAITING
    
    async def check_ready_for_match(
        self, away: set[str] = frozenset()
    ) -> Optional[list[QueuePlayer]]:
        """
        Verifica se há jogadores suficientes para iniciar partida.
        
        Returns:
            Lista de QueuePlayer completos se houver jogadores suficientes,
            None caso contrário.
            
        Os QueuePlayer retornados contêm:
        - summoner_name
        - primary_lane
        - secondary_lane
        - custom_mmr
        - custom_lp
        """
        players = await self._queue_repo.get_ready_players(self.PLAYERS_FOR_MATCH + len(away))
        players = [player for player in players if player.summoner_name not in away]
        
        if len(players) >= self.PLAYERS_FOR_MATCH:
            return list(players[:self.PLAYERS_FOR_MATCH])
        
        return None
    
    async def remove_players_for_match(
        self,
        summoner_names: list[str],
    ) -> int:
        """
        Remove jogadores da fila para uma partida.
        Quem chama segura a trava da fila até o commit da partida.

        Returns:
            Número de jogadores removidos
        """
        removed = await self._queue_repo.remove_many(summoner_names)

        # Atualiza estados
        await self._player_repo.bulk_update_state(
            summoner_names,
            PlayerState.ACCEPTING_MATCH,
        )

        return removed

    @staticmethod
    def _build_queue_rating_snapshot(player: Player) -> tuple[int, int]:
        """Gera o snapshot de rating persistido na fila."""
        player.recalculate_custom_mmr()
        return int(player.custom_lp or 0), int(player.custom_mmr)

    async def reset_bot_counter(self) -> None:
        """O próximo bot volta a ser o Bot1 (nome já na fila é pulado)."""
        await memory_store.delete(self.BOT_COUNTER_KEY)

    async def add_bot_to_queue(self, region: str = "br1") -> dict:
        """
        Adiciona um bot à fila para testes.

        Gera um nome sequencial (Bot1, Bot2, ...), cria o jogador
        caso não exista e insere na fila sem validação Discord.
        """
        import random

        from app.domain.enums.lane import Lane

        max_attempts = 50
        last_error: Optional[Exception] = None

        for _ in range(max_attempts):
            counter = await memory_store.incr(self.BOT_COUNTER_KEY, 1)
            bot_name = f"{BOT_NAME_PREFIX}{counter}"

            lanes = Lane.get_main_lanes()
            primary_lane = random.choice(lanes)
            secondary_options = [lane for lane in lanes if lane != primary_lane]
            secondary_lane = random.choice(secondary_options)

            request = JoinQueueRequest(
                summonerName=bot_name,
                primaryLane=primary_lane,
                secondaryLane=secondary_lane,
                region=region,
            )

            try:
                await self.join_queue(request, require_discord=False)
                return {"success": True, "botName": bot_name}
            except (PlayerAlreadyInQueueError, PlayerBusyError) as exc:
                last_error = exc
                continue
            except PlayerNotFoundError as exc:
                last_error = exc
                continue

        if last_error:
            raise last_error

        raise RuntimeError("Falha ao adicionar bot à fila")
    
    async def get_player_in_queue(
        self,
        summoner_name: str,
    ) -> Optional[QueuePlayerResponse]:
        """Busca jogador específico na fila (apenas ativos)."""
        queue_player = await self._queue_repo.get_by_summoner_name(
            summoner_name, 
            active_only=True
        )
        
        if not queue_player:
            return None
        
        return QueuePlayerResponse(
            summoner_name=queue_player.summoner_name,
            primary_lane=queue_player.primary_lane_enum,
            secondary_lane=queue_player.secondary_lane_enum,
            fill=queue_player.is_fill,
            joined_at=queue_player.join_time,
            wait_time_seconds=queue_player.wait_time_seconds,
            custom_session_id=queue_player.custom_session_id,
        )
    
    async def cleanup_stale_entries(self) -> int:
        """
        Remove jogadores que estão na fila há muito tempo.
        
        Returns:
            Número de jogadores removidos
        """
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=self.MAX_QUEUE_TIME_MINUTES)
        async with DistributedLock("queue").acquire():
            players = await self._queue_repo.get_all_in_queue()
            stale = [p for p in players if p.join_time and p.join_time < cutoff]
            if stale:
                stale_names = [p.summoner_name for p in stale]
                gone = [_removal(p, "stale") for p in stale]
                await self._queue_repo.remove_many(stale_names)
                await self._player_repo.bulk_update_state(stale_names, PlayerState.IDLE)
                await self._queue_repo.commit()
                await self.publish_removals(gone)
        
        return len(stale)
    
    async def clear_queue(self) -> int:
        """
        Limpa toda a fila (admin).
        
        Returns:
            Número de jogadores removidos
        """
        async with DistributedLock("queue").acquire():
            players = await self._queue_repo.get_all_in_queue()
            summoner_names = [p.summoner_name for p in players]
            gone = [_removal(p, "admin_clear") for p in players if not is_system_bot(p.summoner_name)]
            
            count = await self._queue_repo.clear_all()
            
            if summoner_names:
                await self._player_repo.bulk_update_state(
                    summoner_names,
                    PlayerState.IDLE,
                )
                await self._queue_repo.commit()  # o aviso só sai com a fila já gravada
                await self.publish_removals(gone)
            
            return count

    async def publish_removals(self, removed: list[dict[str, str]]) -> None:
        """Fila atual para quem ficou e para quem acabou de ser tirado. Só depois do commit."""
        state = await self.get_queue_state()
        names = {player.summoner_name for player in state.players}
        names.update(gone["summonerName"] for gone in removed)
        await publish_queue_update(state, sorted(names), removed)


def _removal(entry: QueuePlayer, reason: str) -> dict[str, str]:
    # a sessão só endereça o aviso a quem saiu: publish_queue_update a tira do conteúdo
    return {
        "summonerName": entry.summoner_name,
        "reason": reason,
        "customSessionId": entry.custom_session_id,
    }


async def publish_queue_update(
    state: QueueStateResponse, recipients: list[str], removed: list[dict[str, str]] | None = None
) -> None:
    """Manda a fila atual para as telas de quem está nela (e dos `recipients`)."""
    global _publicado
    # o retrato é lido antes de publicar: um mais velho não pode passar por cima de um mais novo
    if _publicado is not None and 0 < state._retrato < _publicado._retrato:
        state = _publicado
    elif state._retrato:  # sem número (montado à mão) não apaga a memória do mais novo
        _publicado = state
    players = [
        {
            "summonerName": player.summoner_name,
            "customSessionId": player.custom_session_id,
            "primaryLane": player.primary_lane.value,
            "secondaryLane": player.secondary_lane.value,
            "customMmr": player.custom_mmr,
            "queuePosition": position,
            "joinTime": player.joined_at.isoformat() if player.joined_at else None,
            "waitTimeSeconds": player.wait_time_seconds,
            "isCurrentPlayer": False,
        }
        for position, player in enumerate(state.players, start=1)
    ]
    removed = removed or []
    sessions = [player.custom_session_id for player in state.players]
    sessions += [gone.get("customSessionId") for gone in removed]
    await event_bus.publish(
        "queue.queue_update",
        {
            "players": state.total_players,
            "playersInQueue": state.total_players,
            "estimatedTime": state.average_wait_time_seconds,
            "playersList": players,
            "playersInQueueList": players,
            "data": players,
            "isActive": True,
            "removed": [
                {"summonerName": gone["summonerName"], "reason": gone["reason"]} for gone in removed
            ],
            "recipients": recipients,
            "customSessionIds": [session for session in sessions if session],
        },
    )


async def publish_queue_events(*, summoner_name: str, state: QueueStateResponse) -> None:
    """Avisa a fila de quem está nela e também quem acabou de sair."""
    recipients = [player.summoner_name for player in state.players]
    await publish_queue_update(state, sorted({summoner_name, *recipients}))
