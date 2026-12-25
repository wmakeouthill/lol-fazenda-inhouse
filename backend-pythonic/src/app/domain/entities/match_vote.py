"""
MatchVote Entity

Entidade para votos de vinculação de partida com LCU.
"""

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Column, DateTime, Integer, String, text
from sqlalchemy.sql import func

from app.infrastructure.database.base import Base


class MatchVote(Base):
    """
    Entidade MatchVote - Voto para vincular partida.
    
    Quando uma partida customizada termina, os jogadores
    votam para vincular com uma partida do histórico do LCU.
    6 votos iguais = vinculação automática.
    """
    
    __tablename__ = "match_votes"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    match_id = Column(Integer, nullable=False, index=True, comment="ID da partida custom")
    player_id = Column(Integer, nullable=False, comment="ID do jogador votante")
    lcu_game_id = Column(BigInteger, nullable=True, comment="ID do jogo no LCU votado")
    winner_team = Column(Integer, nullable=True, comment="Time da casa vencedor no relato (1 ou 2)")
    weight = Column(Integer, nullable=False, default=1, server_default=text("1"))
    result = Column(JSON, nullable=True, comment="Relato do app: jogo lido do LoL")
    # a escolha à mão mora ao lado do relato: uma não apaga o outro
    choice = Column(String(10), nullable=True, comment="blue, red ou cancel")
    choice_weight = Column(Integer, nullable=True)
    choice_changes = Column(Integer, nullable=False, default=0, server_default=text("0"))
    voted_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        comment="Data/hora do voto"
    )
    
    def __repr__(self) -> str:
        return (
            f"<MatchVote(match_id={self.match_id}, "
            f"player_id={self.player_id}, "
            f"lcu_game_id={self.lcu_game_id})>"
        )
