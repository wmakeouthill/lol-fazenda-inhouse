"""
Riot API Service

Serviço de integração com a API oficial da Riot Games.
"""

import asyncio
import logging
import math
import time
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import Enum
from functools import wraps
from typing import Any, Iterator, Optional, cast

import httpx

from app.domain.exceptions import RiotApiError
from app.infrastructure.cache.memory_store import memory_store
from app.infrastructure.database import session as database
from app.infrastructure.repositories.setting_repository_impl import SQLAlchemySettingRepository

logger = logging.getLogger(__name__)

# pedido de usuário recebe o 429 na hora; só tarefa de fundo espera o limite passar (E214)
_WAIT_ON_429: ContextVar[bool] = ContextVar("riot_wait_on_429", default=False)


@contextmanager
def waiting_on_rate_limit() -> Iterator[None]:
    token = _WAIT_ON_429.set(True)
    try:
        yield
    finally:
        _WAIT_ON_429.reset(token)


def waits_on_rate_limit(task):
    """Tarefa de fundo que espera o limite da Riot em vez de desistir."""
    @wraps(task)
    async def run(*args: Any, **kwargs: Any) -> Any:
        with waiting_on_rate_limit():
            return await task(*args, **kwargs)
    return run


class RiotRateLimitError(RiotApiError):
    def __init__(self, retry_after: int):
        super().__init__(f"A Riot pediu para esperar. Tente de novo em {retry_after} s.", status_code=429)
        self.retry_after = retry_after


class Region(str, Enum):
    """Regiões da API da Riot."""
    
    BR1 = "br1"
    EUN1 = "eun1"
    EUW1 = "euw1"
    JP1 = "jp1"
    KR = "kr"
    LA1 = "la1"
    LA2 = "la2"
    NA1 = "na1"
    OC1 = "oc1"
    PH2 = "ph2"
    RU = "ru"
    SG2 = "sg2"
    TH2 = "th2"
    TR1 = "tr1"
    TW2 = "tw2"
    VN2 = "vn2"


class RegionalRoute(str, Enum):
    """Rotas regionais para API V5."""
    
    AMERICAS = "americas"
    ASIA = "asia"
    EUROPE = "europe"
    SEA = "sea"


# Mapeamento de região para rota regional
REGION_TO_ROUTE = {
    Region.BR1: RegionalRoute.AMERICAS,
    Region.LA1: RegionalRoute.AMERICAS,
    Region.LA2: RegionalRoute.AMERICAS,
    Region.NA1: RegionalRoute.AMERICAS,
    Region.KR: RegionalRoute.ASIA,
    Region.JP1: RegionalRoute.ASIA,
    Region.EUN1: RegionalRoute.EUROPE,
    Region.EUW1: RegionalRoute.EUROPE,
    Region.TR1: RegionalRoute.EUROPE,
    Region.RU: RegionalRoute.EUROPE,
    Region.OC1: RegionalRoute.SEA,
    Region.PH2: RegionalRoute.SEA,
    Region.SG2: RegionalRoute.SEA,
    Region.TH2: RegionalRoute.SEA,
    Region.TW2: RegionalRoute.SEA,
    Region.VN2: RegionalRoute.SEA,
}


@dataclass
class Summoner:
    """Dados de um summoner, no formato atual da Riot: sem id, conta ou nome (E215)."""

    puuid: str
    profile_icon_id: int
    revision_date: int
    summoner_level: int


@dataclass
class RankedInfo:
    """Informações de ranked de um jogador."""
    
    league_id: str
    queue_type: str
    tier: str
    rank: str
    puuid: str
    league_points: int
    wins: int
    losses: int
    veteran: bool
    inactive: bool
    fresh_blood: bool
    hot_streak: bool
    
    @property
    def win_rate(self) -> float:
        total = self.wins + self.losses
        return (self.wins / total * 100) if total > 0 else 0.0
    
    @property
    def tier_rank(self) -> str:
        return f"{self.tier} {self.rank}"


@dataclass
class Account:
    """Dados de conta Riot."""
    
    puuid: str
    game_name: str
    tag_line: str
    
    @property
    def riot_id(self) -> str:
        return f"{self.game_name}#{self.tag_line}"


class RiotApiService:
    """
    Serviço de integração com API da Riot.
    
    Funcionalidades:
    - Buscar summoner por PUUID
    - Buscar dados ranked
    - Buscar account por Riot ID
    - Buscar histórico de partidas
    - Cache de respostas
    - Rate limiting básico
    """
    
    BASE_URL_TEMPLATE = "https://{region}.api.riotgames.com"
    REGIONAL_URL_TEMPLATE = "https://{route}.api.riotgames.com"
    
    CACHE_TTL_SUMMONER = 300  # 5 minutos
    CACHE_TTL_RANKED = 60  # 1 minuto
    CACHE_TTL_MATCHES = 300  # 5 minutos
    
    # limites da chave pessoal e de desenvolvimento: (pedidos, segundos)
    RATE_LIMITS = ((20, 1), (100, 120))
    
    def __init__(
        self,
        api_key: str,
        region: Region = Region.BR1,
    ):
        self._api_key = api_key
        self._region = region
        self._sent: deque[float] = deque(maxlen=max(limit for limit, _ in self.RATE_LIMITS))
        self._lock = asyncio.Lock()
    
    async def get_summoner_by_puuid(
        self, puuid: str, region: Optional[Region] = None,
    ) -> Optional[Summoner]:
        """Busca summoner por PUUID."""
        region = region or self._region
        cache_key = f"riot:summoner:puuid:{region.value}:{puuid}"
        
        cached = await memory_store.get(cache_key)
        if cached:
            return self._parse_summoner(cached)
        
        url = f"/lol/summoner/v4/summoners/by-puuid/{puuid}"
        
        try:
            data = await self._request(url, region=region)
            summoner = self._parse_summoner(data)
            await memory_store.set(cache_key, data, ttl=self.CACHE_TTL_SUMMONER)
            return summoner
        except RiotApiError as e:
            if e.status_code == 404:
                return None
            raise
    
    async def get_ranked_info(
        self, puuid: str, region: Optional[Region] = None,
    ) -> list[RankedInfo]:
        """
        Busca informações de ranked de um jogador.
        
        Args:
            puuid: PUUID do jogador
        
        Returns:
            Lista com info de cada fila ranked (SOLO, FLEX)
        """
        region = region or self._region
        cache_key = f"riot:ranked:{region.value}:{puuid}"
        
        cached = cast(Optional[list[dict[str, Any]]], await memory_store.get(cache_key))
        if cached:
            return [self._parse_ranked(r) for r in cached]
        
        url = f"/lol/league/v4/entries/by-puuid/{puuid}"
        
        data = await self._request(url, region=region)
        ranked_list = [self._parse_ranked(r) for r in data]
        
        await memory_store.set(cache_key, data, ttl=self.CACHE_TTL_RANKED)
        
        return ranked_list
    
    async def get_account_by_riot_id(
        self,
        game_name: str,
        tag_line: str,
    ) -> Optional[Account]:
        """
        Busca conta por Riot ID (gameName#tagLine).
        
        Usa API regional (americas, europe, etc).
        """
        cache_key = f"riot:account:{game_name}:{tag_line}".lower()
        
        cached = await memory_store.get(cache_key)
        if cached:
            return self._parse_account(cached)
        
        url = f"/riot/account/v1/accounts/by-riot-id/{game_name}/{tag_line}"
        
        try:
            data = await self._request(url, regional=True, account=True)
            account = self._parse_account(data)
            
            await memory_store.set(cache_key, data, ttl=self.CACHE_TTL_SUMMONER)
            
            return account
        except RiotApiError as e:
            if e.status_code == 404:
                return None
            raise
    
    async def get_match_history(
        self,
        puuid: str,
        start: int = 0,
        count: int = 20,
        queue_type: Optional[int] = None,
    ) -> list[str]:
        """
        Busca histórico de partidas (IDs).
        
        Args:
            puuid: PUUID do jogador
            start: Índice inicial
            count: Quantidade (máx 100)
            queue_type: Tipo de fila (420=Ranked Solo, etc)
        
        Returns:
            Lista de match IDs
        """
        params = {
            "start": start,
            "count": min(count, 100),
        }
        if queue_type:
            params["queue"] = queue_type
        
        url = f"/lol/match/v5/matches/by-puuid/{puuid}/ids"
        
        return await self._request(url, regional=True, params=params)
    
    async def get_champion_mastery_top(
        self,
        puuid: str,
        count: int = 3,
    ) -> list[dict]:
        """
        Busca top N campeões de maestria do jogador.

        Args:
            puuid: PUUID do jogador
            count: Quantidade de campeões (padrão 3)

        Returns:
            Lista de {championId, championLevel, championPoints, ...}
        """
        cache_key = f"riot:mastery:top:{puuid}:{count}"

        cached = await memory_store.get(cache_key)
        if cached:
            return cached

        url = f"/lol/champion-mastery/v4/champion-masteries/by-puuid/{puuid}/top"
        params = {"count": count}

        try:
            data = await self._request(url, params=params)
            await memory_store.set(cache_key, data, ttl=self.CACHE_TTL_SUMMONER)
            return data
        except RiotApiError as e:
            if e.status_code == 404:
                return []
            raise

    async def get_ranked_champions_from_matches(
        self,
        puuid: str,
        count: int = 5,
    ) -> list[dict]:
        """
        Busca as últimas `count` partidas ranqueadas solo e agrega estatísticas
        de campeões para retornar lista de {championName, gamesPlayed, wins, losses, winRate}.

        Usa Match V5 (regional). Retorna [] em caso de erro ou sem partidas.
        """
        try:
            match_ids: list[str] = await self._request(
                f"/lol/match/v5/matches/by-puuid/{puuid}/ids",
                regional=True,
                params={"queue": 420, "count": count},
            )
        except RiotApiError as e:
            if e.status_code == 404:
                return []
            raise

        if not match_ids:
            return []

        champ_stats: dict[str, dict] = {}

        for match_id in match_ids:
            try:
                match_data = await self.get_match_details(match_id)
                if not match_data:
                    continue

                participants = match_data.get("info", {}).get("participants", [])
                for p in participants:
                    if p.get("puuid") != puuid:
                        continue
                    champ = p.get("championName") or str(p.get("championId", ""))
                    if not champ:
                        continue
                    won = p.get("win", False)
                    entry = champ_stats.setdefault(
                        champ,
                        {"championName": champ, "gamesPlayed": 0, "wins": 0, "losses": 0},
                    )
                    entry["gamesPlayed"] += 1
                    if won:
                        entry["wins"] += 1
                    else:
                        entry["losses"] += 1
                    break
            except RiotApiError:
                continue  # partida individual falhou — continua as demais

        sorted_champs = sorted(
            champ_stats.values(), key=lambda c: c["gamesPlayed"], reverse=True
        )
        return [
            {
                **c,
                "winRate": round(c["wins"] / c["gamesPlayed"] * 100, 1) if c["gamesPlayed"] else 0.0,
            }
            for c in sorted_champs[:5]
        ]

    async def get_match_details(self, match_id: str) -> Optional[dict]:
        """
        Busca detalhes de uma partida.
        
        Args:
            match_id: ID da partida (ex: BR1_123456789)
        
        Returns:
            Dados completos da partida
        """
        cache_key = f"riot:match:{match_id}"
        
        cached = await memory_store.get(cache_key)
        if cached:
            return cached
        
        url = f"/lol/match/v5/matches/{match_id}"
        
        try:
            data = await self._request(url, regional=True)
            await memory_store.set(cache_key, data, ttl=self.CACHE_TTL_MATCHES)
            return data
        except RiotApiError as e:
            if e.status_code == 404:
                return None
            raise
    
    # === Private Methods ===
    
    async def _request(
        self,
        endpoint: str,
        regional: bool = False,
        params: Optional[dict] = None,
        region: Optional[Region] = None,
        account: bool = False,
        _max_retries: int = 8,
    ) -> Any:
        """
        Faz requisição à API.

        No 429, só a tarefa de fundo (waiting_on_rate_limit) espera o Retry-After e repete.
        """
        region = region or self._region
        if regional:
            route = REGION_TO_ROUTE.get(region, RegionalRoute.AMERICAS)
            if account and route is RegionalRoute.SEA:
                route = RegionalRoute.ASIA  # account-v1 não tem "sea"; qualquer rota acha a conta
            base_url = self.REGIONAL_URL_TEMPLATE.format(route=route.value)
        else:
            base_url = self.BASE_URL_TEMPLATE.format(region=region.value)

        url = f"{base_url}{endpoint}"
        headers = {"X-Riot-Token": await self._current_key()}

        for attempt in range(1, _max_retries + 1):
            await self._check_rate_limit()

            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    response = await client.get(url, headers=headers, params=params)
            except httpx.HTTPError as e:
                logger.warning("Riot API sem resposta em %s: %s", endpoint, type(e).__name__)
                raise RiotApiError("A Riot não respondeu. Tente de novo.", status_code=504) from e

            if response.status_code == 200:
                return response.json()

            if response.status_code == 429:
                retry_after = max(int(response.headers.get("Retry-After", 60)), 1)
                logger.warning("Riot API 429 em %s: %ds (tentativa %d/%d)",
                               endpoint, retry_after, attempt, _max_retries)
                if not _WAIT_ON_429.get() or attempt == _max_retries:
                    raise RiotRateLimitError(retry_after)
                await asyncio.sleep(retry_after)
                continue

            logger.warning("Riot API %s em %s", response.status_code, endpoint)
            raise RiotApiError(
                self._error_message(response.status_code), status_code=response.status_code
            )

    async def _current_key(self) -> str:
        """A chave salva na tela vale na hora; sem ela, a do ambiente (E213)."""
        try:
            async with database.AsyncSessionLocal() as db:
                saved = await SQLAlchemySettingRepository(db).get_value("riot_api_key")
        except Exception:
            logger.warning("Chave da Riot salva ilegível; usando a do ambiente", exc_info=True)
            saved = None
        return (saved or "").strip() or self._api_key

    @staticmethod
    def _error_message(status_code: int) -> str:
        if status_code in (401, 403):
            return "A chave da Riot está inválida ou vencida. Peça ao administrador para trocar."
        if status_code == 404:
            return "Informação não encontrada na Riot."
        if status_code >= 500:
            return "A Riot está com problema agora. Tente mais tarde."
        return f"A Riot recusou o pedido ({status_code})."

    async def _check_rate_limit(self) -> None:
        """Os dois limites da Riot, contados antes de pedir (E218)."""
        while True:
            async with self._lock:
                now = time.monotonic()
                wait = 0.0
                for limit, window in self.RATE_LIMITS:
                    if len(self._sent) >= limit:
                        wait = max(wait, self._sent[-limit] + window - now)
                if wait <= 0:
                    self._sent.append(now)
                    return
            # espera curta, qualquer um faz; a longa devolve o 429 ao usuário (E214)
            if wait > 1 and not _WAIT_ON_429.get():
                raise RiotRateLimitError(math.ceil(wait))
            await asyncio.sleep(wait)

    def _parse_summoner(self, data: dict) -> Summoner:
        """Converte dados da API para Summoner."""
        return Summoner(
            puuid=data["puuid"],
            profile_icon_id=data["profileIconId"],
            revision_date=data["revisionDate"],
            summoner_level=data["summonerLevel"],
        )
    
    def _parse_account(self, data: dict) -> Account:
        """Converte dados da API para Account; o cache guarda a resposta crua (E321)."""
        return Account(puuid=data["puuid"], game_name=data["gameName"], tag_line=data["tagLine"])

    def _parse_ranked(self, data: dict) -> RankedInfo:
        """Converte dados da API para RankedInfo."""
        return RankedInfo(
            league_id=data.get("leagueId", ""),
            queue_type=data["queueType"],
            tier=data.get("tier", "UNRANKED"),
            rank=data.get("rank", ""),
            puuid=data.get("puuid", ""),
            league_points=data.get("leaguePoints", 0),
            wins=data.get("wins", 0),
            losses=data.get("losses", 0),
            veteran=data.get("veteran", False),
            inactive=data.get("inactive", False),
            fresh_blood=data.get("freshBlood", False),
            hot_streak=data.get("hotStreak", False),
        )


# Factory function para dependency injection
_riot_api_service: Optional[RiotApiService] = None


def get_riot_api_service(api_key: Optional[str] = None) -> RiotApiService:
    """Retorna instância singleton do RiotApiService."""
    global _riot_api_service
    if _riot_api_service is None:
        if not api_key:
            from app.infrastructure.config.settings import get_settings
            api_key = get_settings().RIOT_API_KEY or ""
        _riot_api_service = RiotApiService(api_key=api_key)
    return _riot_api_service
