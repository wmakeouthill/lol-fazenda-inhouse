"""
Riot API Service

Serviço de integração com a API oficial da Riot Games.
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, UTC
from enum import Enum
from typing import Any, Optional, cast

import httpx

from app.domain.exceptions import RiotApiError
from app.infrastructure.cache.memory_store import memory_store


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
    """Dados de um summoner."""
    
    id: str
    account_id: str
    puuid: str
    name: str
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
    summoner_id: str
    summoner_name: str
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
    - Buscar summoner por nome, PUUID, ID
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
    
    # Rate limits (aproximados - Riot varia)
    RATE_LIMIT_REQUESTS = 20
    RATE_LIMIT_WINDOW = 1  # segundo
    
    def __init__(
        self,
        api_key: str,
        region: Region = Region.BR1,
    ):
        self._api_key = api_key
        self._region = region
        self._route = REGION_TO_ROUTE.get(region, RegionalRoute.AMERICAS)
        self._request_count = 0
        self._last_reset = datetime.now(UTC)
        self._lock = asyncio.Lock()
    
    def set_region(self, region: Region) -> None:
        """Altera região."""
        self._region = region
        self._route = REGION_TO_ROUTE.get(region, RegionalRoute.AMERICAS)
    
    async def get_summoner_by_name(self, summoner_name: str) -> Optional[Summoner]:
        """
        Busca summoner por nome.
        
        Args:
            summoner_name: Nome do invocador
        
        Returns:
            Dados do summoner ou None se não encontrado
        """
        cache_key = f"riot:summoner:name:{summoner_name.lower()}"
        
        # Tenta cache
        cached = await memory_store.get(cache_key)
        if cached:
            return Summoner(**cached)
        
        url = f"/lol/summoner/v4/summoners/by-name/{summoner_name}"
        
        try:
            data = await self._request(url)
            summoner = self._parse_summoner(data)
            
            # Cache
            await memory_store.set(cache_key, data, ttl=self.CACHE_TTL_SUMMONER)
            
            return summoner
        except RiotApiError as e:
            if e.status_code == 404:
                return None
            raise
    
    async def get_summoner_by_puuid(self, puuid: str) -> Optional[Summoner]:
        """Busca summoner por PUUID."""
        cache_key = f"riot:summoner:puuid:{puuid}"
        
        cached = await memory_store.get(cache_key)
        if cached:
            return Summoner(**cached)
        
        url = f"/lol/summoner/v4/summoners/by-puuid/{puuid}"
        
        try:
            data = await self._request(url)
            summoner = self._parse_summoner(data)
            await memory_store.set(cache_key, data, ttl=self.CACHE_TTL_SUMMONER)
            return summoner
        except RiotApiError as e:
            if e.status_code == 404:
                return None
            raise
    
    async def get_summoner_by_id(self, summoner_id: str) -> Optional[Summoner]:
        """Busca summoner por ID."""
        url = f"/lol/summoner/v4/summoners/{summoner_id}"
        
        try:
            data = await self._request(url)
            return self._parse_summoner(data)
        except RiotApiError as e:
            if e.status_code == 404:
                return None
            raise
    
    async def get_ranked_info(self, summoner_id: str) -> list[RankedInfo]:
        """
        Busca informações de ranked de um jogador.
        
        Args:
            summoner_id: ID do summoner
        
        Returns:
            Lista com info de cada fila ranked (SOLO, FLEX)
        """
        cache_key = f"riot:ranked:{summoner_id}"
        
        cached = cast(Optional[list[dict[str, Any]]], await memory_store.get(cache_key))
        if cached:
            return [RankedInfo(**r) for r in cached]
        
        url = f"/lol/league/v4/entries/by-summoner/{summoner_id}"
        
        data = await self._request(url)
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
            return Account(**cached)
        
        url = f"/riot/account/v1/accounts/by-riot-id/{game_name}/{tag_line}"
        
        try:
            data = await self._request(url, regional=True)
            account = Account(
                puuid=data["puuid"],
                game_name=data["gameName"],
                tag_line=data["tagLine"],
            )
            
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
        _max_retries: int = 8,
    ) -> Any:
        """
        Faz requisição à API com retry iterativo em 429.

        Nunca usa recursão — usa loop com backoff determinado pelo
        header Retry-After (ou mínimo de 1s). Tenta até _max_retries vezes.
        """
        if regional:
            base_url = self.REGIONAL_URL_TEMPLATE.format(route=self._route.value)
        else:
            base_url = self.BASE_URL_TEMPLATE.format(region=self._region.value)

        url = f"{base_url}{endpoint}"
        headers = {"X-Riot-Token": self._api_key}

        for attempt in range(_max_retries):
            await self._check_rate_limit()

            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(url, headers=headers, params=params)

            if response.status_code == 200:
                return response.json()

            if response.status_code == 429:
                retry_after = int(response.headers.get("Retry-After", 60))
                retry_after = max(retry_after, 1)
                import logging as _log
                _log.getLogger(__name__).warning(
                    "Riot API 429 em %s — aguardando %ds (tentativa %d/%d)",
                    endpoint, retry_after, attempt + 1, _max_retries,
                )
                await asyncio.sleep(retry_after)
                continue  # tenta novamente

            raise RiotApiError(
                f"Riot API error: {response.status_code} - {response.text}",
                status_code=response.status_code,
            )

        raise RiotApiError(
            f"Riot API: limite de retries ({_max_retries}) atingido para {endpoint}",
            status_code=429,
        )
    
    async def _check_rate_limit(self) -> None:
        """Verifica e aplica rate limiting."""
        async with self._lock:
            now = datetime.now(UTC)
            elapsed = (now - self._last_reset).total_seconds()
            
            if elapsed >= self.RATE_LIMIT_WINDOW:
                self._request_count = 0
                self._last_reset = now
            
            if self._request_count >= self.RATE_LIMIT_REQUESTS:
                wait_time = self.RATE_LIMIT_WINDOW - elapsed
                if wait_time > 0:
                    await asyncio.sleep(wait_time)
                self._request_count = 0
                self._last_reset = datetime.now(UTC)
            
            self._request_count += 1
    
    def _parse_summoner(self, data: dict) -> Summoner:
        """Converte dados da API para Summoner."""
        return Summoner(
            id=data["id"],
            account_id=data["accountId"],
            puuid=data["puuid"],
            name=data.get("name", ""),
            profile_icon_id=data["profileIconId"],
            revision_date=data["revisionDate"],
            summoner_level=data["summonerLevel"],
        )
    
    def _parse_ranked(self, data: dict) -> RankedInfo:
        """Converte dados da API para RankedInfo."""
        return RankedInfo(
            league_id=data.get("leagueId", ""),
            queue_type=data["queueType"],
            tier=data.get("tier", "UNRANKED"),
            rank=data.get("rank", ""),
            summoner_id=data["summonerId"],
            summoner_name=data.get("summonerName", ""),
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
