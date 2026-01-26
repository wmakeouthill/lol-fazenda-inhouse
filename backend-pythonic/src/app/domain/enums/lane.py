"""
Lane Enum

Posições/roles no League of Legends.
"""

from enum import Enum


class Lane(str, Enum):
    """
    Posições no jogo.
    """
    
    TOP = "top"
    JUNGLE = "jungle"
    MID = "mid"
    ADC = "adc"
    SUPPORT = "support"
    
    # Fill = aceita qualquer posição
    FILL = "fill"
    
    @classmethod
    def get_main_lanes(cls) -> list["Lane"]:
        """Retorna apenas as lanes principais (sem FILL)."""
        return [cls.TOP, cls.JUNGLE, cls.MID, cls.ADC, cls.SUPPORT]
    
    @property
    def display_name(self) -> str:
        """Nome para exibição."""
        names = {
            Lane.TOP: "Top",
            Lane.JUNGLE: "Jungle",
            Lane.MID: "Mid",
            Lane.ADC: "ADC",
            Lane.SUPPORT: "Support",
            Lane.FILL: "Fill",
        }
        return names.get(self, self.value.capitalize())
