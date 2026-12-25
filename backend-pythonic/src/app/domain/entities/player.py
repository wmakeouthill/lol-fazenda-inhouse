"""
Player Entity

Entidade rica que representa um jogador no sistema.
Contém tanto dados quanto comportamento de negócio.
"""

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, Float, Integer, String
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.orm import Mapped, mapped_column, validates
from sqlalchemy.sql import func

from app.domain.enums.player_state import PlayerState
from app.domain.names import clean_name
from app.infrastructure.database.base import Base


class Player(Base):
    """
    Entidade Player - Jogador do sistema.
    
    Representa um jogador com suas estatísticas, MMR, LP,
    configurações de LCU e dados de campeões favoritos.
    
    Esta é uma ENTIDADE RICA - contém métodos de negócio
    além dos atributos de dados.
    """
    
    __tablename__ = "players"
    
    # === Identificação ===
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    summoner_name: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
        index=True,
        comment="Nome do invocador (GameName#TagLine)",
    )
    summoner_id: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
        comment="ID do Riot",
    )
    puuid: Mapped[Optional[str]] = mapped_column(
        String(100),
        nullable=True,
        comment="PUUID do Riot",
    )
    region: Mapped[str] = mapped_column(
        String(10),
        default="br1",
        comment="Região",
    )
    profile_icon_url: Mapped[Optional[str]] = mapped_column(
        String(255),
        nullable=True,
        comment="URL do ícone",
    )

    # === Estado e exclusão lógica ===
    state: Mapped[str] = mapped_column(
        String(20),
        default=PlayerState.IDLE.value,
        comment="Estado atual do jogador",
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Data de exclusão (soft delete)",
    )
    
    # === Stats Ranqueadas (Riot) ===
    # 1200 é o provisório de quem ainda não teve o elo lido, por onde quer que seja cadastrado
    current_mmr: Mapped[int] = mapped_column(Integer, default=1200, comment="MMR atual ranqueada")
    peak_mmr: Mapped[int] = mapped_column(Integer, default=0, comment="MMR máximo histórico")
    games_played: Mapped[int] = mapped_column(Integer, default=0, comment="Partidas ranqueadas")
    wins: Mapped[int] = mapped_column(Integer, default=0, comment="Vitórias ranqueadas")
    losses: Mapped[int] = mapped_column(Integer, default=0, comment="Derrotas ranqueadas")
    win_streak: Mapped[int] = mapped_column(Integer, default=0, comment="Sequência de vitórias")
    
    # === Stats Customizadas (Sistema) ===
    custom_mmr: Mapped[int] = mapped_column(Integer, default=1200, comment="MMR customizado")
    custom_peak_mmr: Mapped[int] = mapped_column(Integer, default=1200, comment="MMR máximo customizado")
    custom_games_played: Mapped[int] = mapped_column(Integer, default=0, comment="Partidas customizadas")
    custom_wins: Mapped[int] = mapped_column(Integer, default=0, comment="Vitórias customizadas")
    custom_losses: Mapped[int] = mapped_column(Integer, default=0, comment="Derrotas customizadas")
    custom_win_streak: Mapped[int] = mapped_column(Integer, default=0, comment="Sequência atual de vitórias")
    custom_loss_streak: Mapped[int] = mapped_column(Integer, default=0, comment="Sequência atual de derrotas")
    custom_lp: Mapped[int] = mapped_column(Integer, default=0, comment="LP no sistema customizado")
    
    # === KDA Stats ===
    avg_kills: Mapped[float] = mapped_column(Float, default=0.0, comment="Média de kills")
    avg_deaths: Mapped[float] = mapped_column(Float, default=0.0, comment="Média de mortes")
    avg_assists: Mapped[float] = mapped_column(Float, default=0.0, comment="Média de assistências")
    kda_ratio: Mapped[float] = mapped_column(Float, default=0.0, comment="Razão KDA calculada")
    
    # === Campeões e Títulos (JSON) ===
    favorite_champion: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
        comment="Campeão favorito",
    )
    player_stats_draft: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Top 5 campeões em customs",
    )
    mastery_champions: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Top 3 maestria",
    )
    ranked_champions: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Top 5 ranqueada",
    )
    championship_titles: Mapped[Optional[list[dict[str, Any]]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Títulos conquistados",
    )
    
    # === LCU Config ===
    lcu_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="Porta do LCU")
    lcu_protocol: Mapped[Optional[str]] = mapped_column(String(10), nullable=True, comment="Protocolo (https)")
    lcu_password: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="Senha do LCU")
    
    # === Timestamps ===
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        comment="Data de criação",
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        onupdate=func.now(),
        comment="Última atualização",
    )
    
    # =========================================
    # MÉTODOS DE DOMÍNIO (Rich Entity)
    # =========================================
    
    @validates("summoner_name")
    def _gravar_nome_composto(self, _campo: str, nome: str) -> str:
        """Todo caminho de cadastro grava o nome na mesma forma (E302)."""
        return clean_name(nome)

    @property
    def display_name(self) -> str:
        """Retorna nome formatado para exibição."""
        return self.summoner_name
    
    @property
    def game_name(self) -> str:
        """Retorna apenas o nome do jogo (sem tag)."""
        if "#" in self.summoner_name:
            return self.summoner_name.split("#")[0]
        return self.summoner_name
    
    @property
    def tag_line(self) -> str:
        """Retorna apenas a tag (sem nome)."""
        if "#" in self.summoner_name:
            return self.summoner_name.split("#")[1]
        return ""
    
    @property
    def win_rate(self) -> float:
        """Calcula taxa de vitória em partidas customizadas."""
        total = self.custom_wins + self.custom_losses
        if total == 0:
            return 0.0
        return round((self.custom_wins / total) * 100, 1)
    
    @property
    def ranked_win_rate(self) -> float:
        """Calcula taxa de vitória em ranqueadas."""
        total = self.wins + self.losses
        if total == 0:
            return 0.0
        return round((self.wins / total) * 100, 1)
    
    @property
    def has_lcu_config(self) -> bool:
        """Verifica se jogador tem LCU configurado."""
        return all([self.lcu_port, self.lcu_protocol, self.lcu_password])
    
    # === Métodos de Negócio ===
    
    def add_win(self, lp_gained: int = 0) -> None:
        """
        Registra uma vitória.
        
        Args:
            lp_gained: LP ganho na vitória (calculado externamente)
        """
        self.custom_wins += 1
        self.custom_games_played += 1
        self.custom_lp += lp_gained
        self.custom_win_streak += 1
        
        # Atualiza peak MMR se necessário
        if self.custom_mmr > self.custom_peak_mmr:
            self.custom_peak_mmr = self.custom_mmr
    
    def add_loss(self, lp_lost: int = 0) -> None:
        """
        Registra uma derrota.
        
        Args:
            lp_lost: LP perdido na derrota (valor positivo)
        """
        self.custom_losses += 1
        self.custom_games_played += 1
        self.custom_lp = max(0, self.custom_lp - lp_lost)
        self.custom_win_streak = 0
    
    def update_kda(self, kills: float, deaths: float, assists: float) -> None:
        """
        Atualiza média de KDA.
        
        Args:
            kills: Kills da partida
            deaths: Deaths da partida
            assists: Assists da partida
        """
        games = self.custom_games_played
        if games == 0:
            games = 1
        
        # Média móvel
        self.avg_kills = ((self.avg_kills * (games - 1)) + kills) / games
        self.avg_deaths = ((self.avg_deaths * (games - 1)) + deaths) / games
        self.avg_assists = ((self.avg_assists * (games - 1)) + assists) / games
        
        # Calcula KDA ratio (kills + assists) / max(deaths, 1)
        deaths_safe = max(self.avg_deaths, 1)
        self.kda_ratio = round((self.avg_kills + self.avg_assists) / deaths_safe, 2)
    
    def update_mmr(self, new_mmr: int) -> None:
        """
        Atualiza MMR e peak se necessário.
        
        Args:
            new_mmr: Novo valor de MMR
        """
        self.custom_mmr = new_mmr
        if new_mmr > (self.custom_peak_mmr or 0):  # jogador ainda não gravado não tem pico
            self.custom_peak_mmr = new_mmr
    
    @property
    def shown_peak_mmr(self) -> int:
        """Recorde para mostrar: 0 quando o 1200 do cadastro nunca foi alcançado (E359)."""
        reached = self.custom_mmr == 1200 and (
            self.custom_games_played > 0 or self.current_mmr != 1200
        )
        if self.custom_peak_mmr == 1200 and not reached:
            return 0
        return self.custom_peak_mmr or 0

    def recalculate_custom_mmr(self) -> None:
        """A única conta do MMR: elo salvo mais LP (E231)."""
        self.update_mmr((self.current_mmr or 1200) + (self.custom_lp or 0))

    def configure_lcu(self, port: int, protocol: str, password: str) -> None:
        """
        Configura conexão com League Client.
        
        Args:
            port: Porta do LCU
            protocol: Protocolo (https)
            password: Senha de autenticação
        """
        self.lcu_port = port
        self.lcu_protocol = protocol
        self.lcu_password = password
    
    def add_championship_title(self, title: dict[str, Any]) -> None:
        """
        Adiciona um título de campeonato.
        
        Args:
            title: Dict com dados do título (nome, data, etc)
        """
        # lista nova: o banco não percebe mudança dentro da mesma coluna JSON
        self.championship_titles = [*(self.championship_titles or []), title]

    @property
    def granted_lp(self) -> int:
        """LP dado por administrador (ajuste ou título), que não vem de partida (E260)."""
        titles = self.championship_titles or []
        return sum(int(title.get("lp", 0)) for title in titles if isinstance(title, dict))
    
    def to_leaderboard_dict(self) -> dict[str, Any]:
        """Retorna dados para exibição no leaderboard."""
        return {
            "summoner_name": self.summoner_name,
            "custom_lp": self.custom_lp,
            "custom_mmr": self.custom_mmr,
            "custom_wins": self.custom_wins,
            "custom_losses": self.custom_losses,
            "win_rate": self.win_rate,
            "kda_ratio": self.kda_ratio,
            "favorite_champion": self.favorite_champion,
        }
    
    def __repr__(self) -> str:
        return f"<Player(id={self.id}, summoner_name='{self.summoner_name}', lp={self.custom_lp})>"
