"""
Champion Service

Serviço para buscar dados de campeões do Data Dragon da Riot.
"""

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, UTC
from typing import Optional

import httpx

from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.external.champion_fallback import CHAMPION_ID_TO_KEY

logger = logging.getLogger(__name__)

# o que dados antigos guardaram no lugar do nome: "32", "Champion_32", "Champion 32"
_ONLY_ID = re.compile(r"(?:champion[_ ]?)?(\d+)", re.IGNORECASE)


@dataclass
class Champion:
    """Dados de um campeão."""
    
    id: int
    key: str  # Nome interno (ex: "Aatrox")
    name: str  # Nome de exibição (ex: "Aatrox")
    title: str
    tags: list[str]  # ["Fighter", "Tank"]
    image_url: str
    splash_url: str
    
    @property
    def is_fighter(self) -> bool:
        return "Fighter" in self.tags
    
    @property
    def is_mage(self) -> bool:
        return "Mage" in self.tags
    
    @property
    def is_assassin(self) -> bool:
        return "Assassin" in self.tags
    
    @property
    def is_marksman(self) -> bool:
        return "Marksman" in self.tags
    
    @property
    def is_support(self) -> bool:
        return "Support" in self.tags
    
    @property
    def is_tank(self) -> bool:
        return "Tank" in self.tags


class ChampionService:
    """
    Serviço de dados de campeões.
    
    Busca dados do Data Dragon e mantém cache local.
    Atualiza periodicamente (1h por padrão).
    """
    
    DATA_DRAGON_BASE = "https://ddragon.leagueoflegends.com"
    VERSIONS_URL = f"{DATA_DRAGON_BASE}/api/versions.json"
    CHAMPIONS_URL_TEMPLATE = "{base}/cdn/{version}/data/{locale}/champion.json"
    IMAGE_URL_TEMPLATE = "{base}/cdn/{version}/img/champion/{image}"
    SPLASH_URL_TEMPLATE = "{base}/cdn/img/champion/splash/{key}_0.jpg"
    
    DEFAULT_LOCALE = "pt_BR"
    CACHE_TTL_SECONDS = 3600  # 1 hora
    LOAD_TIMEOUT_SECONDS = 8  # a tela desiste do pedido em 15 s
    
    def __init__(
        self,
        locale: str = DEFAULT_LOCALE,
        cache_ttl: int = CACHE_TTL_SECONDS,
    ):
        self._locale = locale
        self._cache_ttl = cache_ttl
        self._champions: dict[int, Champion] = {}
        self._champions_by_key: dict[str, Champion] = {}
        self._champions_by_name: dict[str, Champion] = {}
        self._version: Optional[str] = None
        self._last_refresh: Optional[datetime] = None
        self._lock = asyncio.Lock()
        self._load_lock = asyncio.Lock()
        self._refresh_task: Optional[asyncio.Task] = None
        self._background_refresh_task: Optional[asyncio.Task] = None
    
    async def initialize(self) -> int:
        """
        Inicializa o serviço carregando dados.
        
        Returns:
            Número de campeões carregados
        """
        return await self.refresh()
    
    async def refresh(self) -> int:
        """
        Atualiza cache de campeões do Data Dragon.
        
        Returns:
            Número de campeões carregados
        """
        async with self._lock:
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    # Busca versão mais recente
                    versions_resp = await client.get(self.VERSIONS_URL)
                    versions_resp.raise_for_status()
                    versions = versions_resp.json()
                    self._version = versions[0]
                    
                    # Busca dados dos campeões
                    champions_url = self.CHAMPIONS_URL_TEMPLATE.format(
                        base=self.DATA_DRAGON_BASE,
                        version=self._version,
                        locale=self._locale,
                    )
                    
                    champs_resp = await client.get(champions_url)
                    champs_resp.raise_for_status()
                    data = champs_resp.json()
                    
                    # Processa campeões
                    self._champions.clear()
                    self._champions_by_key.clear()
                    self._champions_by_name.clear()
                    
                    for key, champ_data in data.get("data", {}).items():
                        champion = self._parse_champion(champ_data)
                        self._champions[champion.id] = champion
                        self._champions_by_key[champion.key.lower()] = champion
                        self._champions_by_name[champion.name.lower()] = champion
                    
                    self._last_refresh = datetime.now(UTC)
                    
                    await event_bus.publish("champions.refreshed", {
                        "version": self._version,
                        "count": len(self._champions),
                    })
                    
                    return len(self._champions)
                    
            except Exception as e:
                logger.warning("Falha ao buscar campeões no Data Dragon: %s", e)
                await event_bus.publish("champions.refresh_error", {
                    "error": str(e),
                })
                raise
    
    def start_auto_refresh(self) -> None:
        """Inicia task de atualização automática."""
        if self._refresh_task is None:
            self._refresh_task = asyncio.create_task(self._auto_refresh_task())
    
    def stop_auto_refresh(self) -> None:
        """Para task de atualização automática."""
        if self._refresh_task is not None:
            self._refresh_task.cancel()
            self._refresh_task = None
    
    async def get_all(self) -> list[Champion]:
        """Retorna todos os campeões."""
        await self._ensure_loaded()
        return list(self._champions.values())
    
    async def get_all_champions(self) -> list[Champion]:
        """Alias para get_all - usado pelas tasks."""
        return await self.get_all()
    
    async def refresh_champions(self) -> int:
        """Alias para refresh - usado pelas tasks."""
        return await self.refresh()
    
    def is_unknown(self, champion_id: int) -> bool:
        """A lista está carregada e este id não está nela."""
        return bool(self._champions) and champion_id not in self._champions

    def name_of(self, champion_id: object, name: object = None) -> str:
        """Nome pelo id, na lista já carregada; sem ele, o nome gravado ou "Champion_N" (E328)."""
        written = str(name or "").strip()
        numbered = _ONLY_ID.fullmatch(written)
        number = str(champion_id or "")
        number = numbered.group(1) if numbered else number if number.isdigit() else ""
        known = self._champions.get(int(number)) if number else None
        if known:
            return known.name
        if written and not numbered:
            return written
        return f"Champion_{number}" if number else ""

    async def load_if_numbered(self, *names: object) -> None:
        """Carrega a lista só quando há nome gravado só com número."""
        if any(_ONLY_ID.fullmatch(str(name or "").strip()) for name in names):
            await self.get_all()

    async def get_by_id(self, champion_id: int) -> Optional[Champion]:
        """Busca campeão por ID."""
        await self._ensure_loaded()
        return self._champions.get(champion_id)
    
    async def get_by_key(self, key: str) -> Optional[Champion]:
        """Busca campeão por key (nome interno)."""
        await self._ensure_loaded()
        return self._champions_by_key.get(key.lower())
    
    async def get_by_name(self, name: str) -> Optional[Champion]:
        """Busca campeão por nome de exibição."""
        await self._ensure_loaded()
        return self._champions_by_name.get(name.lower())
    
    async def search(self, query: str) -> list[Champion]:
        """
        Busca campeões por nome parcial.
        
        Args:
            query: Termo de busca
        
        Returns:
            Lista de campeões que contêm o termo
        """
        await self._ensure_loaded()
        query_lower = query.lower()
        
        return [
            c for c in self._champions.values()
            if query_lower in c.name.lower() or query_lower in c.key.lower()
        ]
    
    async def get_by_role(self, role: str) -> list[Champion]:
        """
        Busca campeões por role/tag.
        
        Args:
            role: Tag como "Fighter", "Mage", "Assassin", etc.
        
        Returns:
            Lista de campeões com a tag
        """
        await self._ensure_loaded()
        role_normalized = role.capitalize()
        
        return [c for c in self._champions.values() if role_normalized in c.tags]
    
    async def get_random(self, exclude_ids: Optional[list[int]] = None) -> Optional[Champion]:
        """
        Retorna campeão aleatório.
        
        Args:
            exclude_ids: IDs a excluir da seleção
        
        Returns:
            Campeão aleatório ou None se todos excluídos
        """
        import random
        
        await self._ensure_loaded()
        
        available = [
            c for c in self._champions.values()
            if exclude_ids is None or c.id not in exclude_ids
        ]
        
        return random.choice(available) if available else None
    
    def get_version(self) -> Optional[str]:
        """Retorna versão atual do Data Dragon."""
        return self._version
    
    def get_stats(self) -> dict:
        """Retorna estatísticas do cache."""
        return {
            "version": self._version,
            "total_champions": len(self._champions),
            "last_refresh": self._last_refresh.isoformat() if self._last_refresh else None,
            "locale": self._locale,
        }
    
    # === Private Methods ===
    
    def _parse_champion(self, data: dict) -> Champion:
        """Converte dados do Data Dragon para Champion."""
        champ_id = int(data["key"])
        key = data["id"]
        
        return Champion(
            id=champ_id,
            key=key,
            name=data["name"],
            title=data.get("title", ""),
            tags=data.get("tags", []),
            image_url=self.IMAGE_URL_TEMPLATE.format(
                base=self.DATA_DRAGON_BASE,
                version=self._version,
                image=data.get("image", {}).get("full", f"{key}.png"),
            ),
            splash_url=self.SPLASH_URL_TEMPLATE.format(
                base=self.DATA_DRAGON_BASE,
                key=key,
            ),
        )
    
    async def _ensure_loaded(self) -> None:
        """Garante que os dados foram carregados."""
        if not self._champions:
            # os 10 pedem a lista juntos: só o primeiro espera a rede
            async with self._load_lock:
                if not self._champions:
                    try:
                        await asyncio.wait_for(self.refresh(), self.LOAD_TIMEOUT_SECONDS)
                    except Exception:
                        self._load_fallback()
        elif self._last_refresh:
            elapsed = datetime.now(UTC) - self._last_refresh
            if elapsed > timedelta(seconds=self._cache_ttl):
                # Refresh em background para não bloquear
                if self._background_refresh_task is None or self._background_refresh_task.done():
                    self._background_refresh_task = asyncio.create_task(self.refresh())
    
    def _load_fallback(self) -> None:
        """Lista local, para o draft não depender do Data Dragon."""
        for champion_id, key in CHAMPION_ID_TO_KEY.items():
            champion = Champion(
                id=champion_id,
                key=key,
                name=key,
                title="",
                tags=[],
                image_url="",
                splash_url=self.SPLASH_URL_TEMPLATE.format(base=self.DATA_DRAGON_BASE, key=key),
            )
            self._champions[champion_id] = champion
            self._champions_by_key[key.lower()] = champion
            self._champions_by_name[key.lower()] = champion
        # vence o cache em 1 minuto, para tentar o Data Dragon de novo
        self._last_refresh = datetime.now(UTC) - timedelta(seconds=self._cache_ttl - 60)
    
    async def _auto_refresh_task(self) -> None:
        """Task de atualização automática."""
        try:
            while True:
                await asyncio.sleep(self._cache_ttl)
                try:
                    await self.refresh()
                except Exception:
                    pass  # Erro já logado no refresh
        except asyncio.CancelledError:
            logger.info("Auto refresh de campeões cancelado")
            raise


# Factory function para dependency injection
_champion_service: Optional[ChampionService] = None


def get_champion_service() -> ChampionService:
    """Retorna instância singleton do ChampionService."""
    global _champion_service
    if _champion_service is None:
        _champion_service = ChampionService()
    return _champion_service
