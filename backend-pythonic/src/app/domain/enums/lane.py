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
    def parse(cls, value: object) -> "Lane":
        """Como o pedido chega: `bot` é `adc`, vazio é qualquer uma, o resto é recusado (E333)."""
        if isinstance(value, cls):
            return value
        text = str(value or "").strip().lower()
        try:
            return cls({"bot": "adc", "": "fill"}.get(text, text))
        except ValueError:
            raise ValueError(
                f"Posição desconhecida: {value}. Use top, jungle, mid, bot, support ou fill."
            ) from None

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


def lane_badge(assigned: str | None, primary: str | None, secondary: str | None) -> str | None:
    """
    Selo da lane dada: `primary`, `secondary` ou `autofill`; None se não se sabe o pedido.

    Única conta do selo: a partida, o rodízio e a tela leem daqui. Quem aceita qualquer
    lane não é autofill.
    """
    if not assigned or not primary:
        return None
    given, first, second = (
        {"bot": "adc"}.get(lane, lane)
        for lane in (str(value or "").strip().lower() for value in (assigned, primary, secondary))
    )
    if first in (given, "fill"):
        return "primary"
    if second in (given, "fill"):
        return "secondary"
    return "autofill"
