"""
LCU Service

Serviço de integração com o League Client Update (cliente local do LoL).
"""

import asyncio
import base64
import re
import ssl
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Optional

import httpx

from app.domain.exceptions import LcuConnectionError
from app.infrastructure.cache.concurrency import event_bus


class GameflowPhase(str, Enum):
    """Fases do fluxo de jogo no cliente."""
    
    NONE = "None"
    LOBBY = "Lobby"
    MATCHMAKING = "Matchmaking"
    READY_CHECK = "ReadyCheck"
    CHAMP_SELECT = "ChampSelect"
    GAME_START = "GameStart"
    IN_PROGRESS = "InProgress"
    WAITING_FOR_STATS = "WaitingForStats"
    PRE_END_OF_GAME = "PreEndOfGame"
    END_OF_GAME = "EndOfGame"
    RECONNECT = "Reconnect"
    TERMINATED_IN_ERROR = "TerminatedInError"


@dataclass
class LcuCredentials:
    """Credenciais de conexão com o LCU."""
    
    port: int
    password: str
    pid: int
    protocol: str = "https"
    
    @property
    def base_url(self) -> str:
        return f"{self.protocol}://127.0.0.1:{self.port}"
    
    @property
    def auth_header(self) -> str:
        credentials = f"riot:{self.password}"
        encoded = base64.b64encode(credentials.encode()).decode()
        return f"Basic {encoded}"


@dataclass
class CurrentSummoner:
    """Dados do summoner logado no cliente."""
    
    account_id: int
    display_name: str
    internal_name: str
    puuid: str
    summoner_id: int
    summoner_level: int
    profile_icon_id: int
    
    @property
    def summoner_name(self) -> str:
        return self.display_name or self.internal_name


@dataclass
class LobbyMember:
    """Membro de um lobby."""
    
    summoner_id: int
    summoner_name: str
    puuid: str
    is_leader: bool
    is_ready: bool
    team_id: int


class LcuService:
    """
    Serviço de integração com o League Client Update.
    
    Funcionalidades:
    - Detectar e conectar ao cliente
    - Buscar summoner atual
    - Criar/gerenciar lobby
    - Monitorar estado do jogo
    - Enviar convites
    """
    
    LOCKFILE_NAME = "lockfile"
    LOBBY_ENDPOINT = "/lol-lobby/v2/lobby"
    DEFAULT_INSTALL_PATHS = [
        "C:/Riot Games/League of Legends",
        "D:/Riot Games/League of Legends",
        "C:/Program Files/Riot Games/League of Legends",
        "C:/Program Files (x86)/Riot Games/League of Legends",
    ]
    
    def __init__(self, credentials: Optional[LcuCredentials] = None):
        self._credentials = credentials
        self._client: Optional[httpx.AsyncClient] = None
        self._connected = False
    
    async def connect(self) -> bool:
        """
        Conecta ao cliente do LoL.
        
        Tenta ler lockfile para obter credenciais.
        
        Returns:
            True se conectou com sucesso
        """
        if self._connected and self._credentials:
            return True
        
        # Tenta ler lockfile
        credentials = self._read_lockfile()
        if not credentials:
            return False
        
        self._credentials = credentials
        
        # Cria cliente HTTP com SSL configurado
        ssl_context = ssl.create_default_context()
        ssl_context.minimum_version = ssl.TLSVersion.TLSv1_2
        
        self._client = httpx.AsyncClient(
            base_url=credentials.base_url,
            headers={
                "Authorization": credentials.auth_header,
                "Content-Type": "application/json",
            },
            verify=ssl_context,
            timeout=30.0,
        )
        
        # Testa conexão
        try:
            summoner = await self.get_current_summoner()
            self._connected = True
            
            await event_bus.publish("lcu.connected", {
                "summoner_name": summoner.summoner_name if summoner else "Unknown",
                "port": credentials.port,
            })
            
            return True
        except Exception as e:
            self._connected = False
            await event_bus.publish("lcu.connection_failed", {
                "error": str(e),
            })
            return False
    
    async def disconnect(self) -> None:
        """Desconecta do cliente."""
        if self._client:
            await self._client.aclose()
            self._client = None
        self._connected = False
        self._credentials = None
    
    def configure(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        protocol: str = "https",
        password: str = "",
    ) -> None:
        """
        Configura credenciais de conexão manualmente.
        
        Usado pelo Electron para passar credenciais do lockfile.
        
        Args:
            host: Host do LCU (geralmente 127.0.0.1)
            port: Porta do LCU
            protocol: Protocolo (http ou https)
            password: Senha do lockfile
        """
        if port > 0 and password:
            self._credentials = LcuCredentials(
                port=port,
                password=password,
                pid=0,  # PID não é necessário quando configurado manualmente
                protocol=protocol,
            )
            # Reseta cliente para forçar reconexão com novas credenciais
            self._connected = False
            if self._client:
                # Não fecha sincronamente, deixa para próxima conexão
                self._client = None
    
    @property
    def is_connected(self) -> bool:
        """Verifica se está conectado."""
        return self._connected and self._credentials is not None
    
    async def get_current_summoner(self) -> Optional[CurrentSummoner]:
        """Busca dados do summoner logado."""
        data = await self._request("GET", "/lol-summoner/v1/current-summoner")
        if not data:
            return None
        
        # a 16.24 manda displayName vazio: o nome é gameName#tagLine (E233)
        game_name, tag_line = data.get("gameName"), data.get("tagLine")
        display_name = (
            f"{game_name}#{tag_line}" if game_name and tag_line else data.get("displayName", "")
        )

        return CurrentSummoner(
            account_id=data.get("accountId", 0),
            display_name=display_name,
            internal_name=data.get("internalName", ""),
            puuid=data.get("puuid", ""),
            summoner_id=data.get("summonerId", 0),
            summoner_level=data.get("summonerLevel", 0),
            profile_icon_id=data.get("profileIconId", 0),
        )
    
    async def get_ranked_stats(self) -> Optional[dict]:
        """Busca stats ranked do jogador atual via LCU (/lol-ranked/v1/current-ranked-stats)."""
        return await self._request("GET", "/lol-ranked/v1/current-ranked-stats")

    async def get_gameflow_phase(self) -> GameflowPhase:
        """Busca fase atual do fluxo de jogo."""
        data = await self._request("GET", "/lol-gameflow/v1/gameflow-phase")
        
        try:
            return GameflowPhase(data)
        except ValueError:
            return GameflowPhase.NONE
    
    async def get_lobby(self) -> Optional[dict]:
        """Busca informações do lobby atual."""
        return await self._request("GET", self.LOBBY_ENDPOINT)
    
    async def create_lobby(self, queue_id: int = 430) -> Optional[dict]:
        """
        Cria um lobby.
        
        Args:
            queue_id: ID da fila (430 = Normal Blind, 400 = Normal Draft, 
                      420 = Ranked Solo, 440 = Ranked Flex, etc.)
        
        Returns:
            Dados do lobby criado
        """
        return await self._request(
            "POST",
            self.LOBBY_ENDPOINT,
            json={"queueId": queue_id},
        )
    
    async def create_custom_lobby(
        self,
        name: str = "Inhouse Custom",
        team_size: int = 5,
        spectator_policy: str = "AllAllowed",
        map_id: int = 11,  # Summoner's Rift
        mode: str = "CLASSIC",
    ) -> Optional[dict]:
        """
        Cria lobby customizado.
        
        Args:
            name: Nome do lobby
            team_size: Tamanho do time (1-5)
            spectator_policy: Política de espectadores
            map_id: ID do mapa (11 = Summoner's Rift, 12 = Howling Abyss)
            mode: Modo de jogo
        
        Returns:
            Dados do lobby
        """
        config = {
            "customGameLobby": {
                "configuration": {
                    "gameMode": mode,
                    "mapId": map_id,
                    "spectatorPolicy": spectator_policy,
                    "teamSize": team_size,
                    "mutators": {"id": 1},
                },
                "lobbyName": name,
                "lobbyPassword": "",
            },
            "isCustom": True,
        }
        
        return await self._request("POST", self.LOBBY_ENDPOINT, json=config)
    
    async def leave_lobby(self) -> bool:
        """Sai do lobby atual."""
        result = await self._request("DELETE", self.LOBBY_ENDPOINT)
        return result is not None
    
    async def invite_to_lobby(self, summoner_ids: list[int]) -> bool:
        """
        Envia convites para o lobby.
        
        Args:
            summoner_ids: Lista de IDs de summoners para convidar
        
        Returns:
            True se enviou convites
        """
        invitations = [
            {"toSummonerId": sid} for sid in summoner_ids
        ]
        
        result = await self._request(
            "POST",
            "/lol-lobby/v2/lobby/invitations",
            json=invitations,
        )
        
        return result is not None
    
    async def get_lobby_members(self) -> list[LobbyMember]:
        """Busca membros do lobby atual."""
        lobby = await self.get_lobby()
        if not lobby:
            return []
        
        members = []
        for member in lobby.get("members", []):
            members.append(LobbyMember(
                summoner_id=member.get("summonerId", 0),
                summoner_name=member.get("summonerName", ""),
                puuid=member.get("puuid", ""),
                is_leader=member.get("isLeader", False),
                is_ready=member.get("ready", False),
                team_id=member.get("teamId", 0),
            ))
        
        return members
    
    async def start_champ_select(self) -> bool:
        """Inicia seleção de campeões (se líder e todos prontos)."""
        result = await self._request(
            "POST",
            "/lol-lobby/v2/lobby/matchmaking/search",
        )
        return result is not None
    
    async def get_match_history(
        self,
        puuid: str,
        begin_index: int = 0,
        end_index: int = 20,
    ) -> list[dict]:
        """
        Busca histórico de partidas via LCU.
        
        Args:
            puuid: PUUID do jogador
            begin_index: Índice inicial
            end_index: Índice final
        
        Returns:
            Lista de partidas
        """
        data = await self._request(
            "GET",
            f"/lol-match-history/v1/products/lol/{puuid}/matches",
            params={
                "begIndex": begin_index,
                "endIndex": end_index,
            },
        )
        
        if data and "games" in data:
            return data["games"].get("games", [])
        
        return []

    async def get_game_details(self, game_id: int) -> Optional[dict]:
        """Busca detalhes completos de um jogo especifico do historico do LCU."""
        return await self._request(
            "GET",
            f"/lol-match-history/v1/games/{game_id}",
        )

    async def get_live_game(self) -> Optional[dict]:
        """Busca informações do jogo ao vivo."""
        return await self._request("GET", "/lol-gameflow/v1/session")
    
    async def accept_ready_check(self) -> bool:
        """Aceita ready check."""
        result = await self._request("POST", "/lol-matchmaking/v1/ready-check/accept")
        return result is not None
    
    async def decline_ready_check(self) -> bool:
        """Recusa ready check."""
        result = await self._request("POST", "/lol-matchmaking/v1/ready-check/decline")
        return result is not None
    
    # === Private Methods ===
    
    def _read_lockfile(self) -> Optional[LcuCredentials]:
        """Lê lockfile do cliente para obter credenciais."""
        for install_path in self.DEFAULT_INSTALL_PATHS:
            lockfile_path = Path(install_path) / self.LOCKFILE_NAME
            
            if lockfile_path.exists():
                try:
                    content = lockfile_path.read_text()
                    parts = content.strip().split(":")
                    
                    if len(parts) >= 5:
                        return LcuCredentials(
                            pid=int(parts[1]),
                            port=int(parts[2]),
                            password=parts[3],
                            protocol=parts[4],
                        )
                except Exception:
                    continue
        
        # Tenta via processo
        return self._find_credentials_from_process()
    
    def _find_credentials_from_process(self) -> Optional[LcuCredentials]:
        """Tenta encontrar credenciais via processo do cliente."""
        import subprocess
        
        try:
            # Windows: busca processo do LeagueClientUx
            result = subprocess.run(
                ["wmic", "process", "where", 
                 "name='LeagueClientUx.exe'", "get", "commandline"],
                capture_output=True,
                text=True,
            )
            
            output = result.stdout
            
            # Extrai port e password
            port_match = re.search(r'--app-port=(\d+)', output)
            password_match = re.search(r'--remoting-auth-token=([\w-]+)', output)
            pid_match = re.search(r'--app-pid=(\d+)', output)
            
            if port_match and password_match:
                return LcuCredentials(
                    port=int(port_match.group(1)),
                    password=password_match.group(1),
                    pid=int(pid_match.group(1)) if pid_match else 0,
                )
        except Exception:
            pass
        
        return None
    
    async def _request(
        self,
        method: str,
        endpoint: str,
        json: Optional[Any] = None,
        params: Optional[dict] = None,
    ) -> Any:
        """Faz requisição ao LCU."""
        if not self._client and not await self.connect():
            raise LcuConnectionError("Não conectado ao cliente")

        if not self._client:
            raise LcuConnectionError("Cliente HTTP não inicializado")
        
        try:
            response = await self._client.request(
                method,
                endpoint,
                json=json,
                params=params,
            )
            
            if response.status_code == 204:
                return {}
            
            if response.status_code == 404:
                return None  # não há: sem jogo, sem sala
            
            if response.status_code >= 400:
                raise LcuConnectionError(f"LoL respondeu {response.status_code}")
            
            return response.json()
            
        except LcuConnectionError:
            raise
        except httpx.ConnectError:
            self._connected = False
            raise LcuConnectionError("Conexão perdida com o cliente")
        except Exception as e:
            raise LcuConnectionError(f"Erro na requisição: {str(e)}")


# Factory function para dependency injection
_lcu_service: Optional[LcuService] = None


def get_lcu_service() -> LcuService:
    """Retorna instância singleton do LcuService."""
    global _lcu_service
    if _lcu_service is None:
        _lcu_service = LcuService()
    return _lcu_service
