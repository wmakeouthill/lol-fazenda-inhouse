"""E278: requirements.txt aceita só o que o pyproject (que monta a imagem) aceita."""

import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.version import Version

RAIZ = Path(__file__).resolve().parents[2]


def _faixa(restricao: str) -> set[str]:
    """`^1.2.3` do poetry: até a próxima mudança do primeiro número que não é zero."""
    minimo = restricao.removeprefix("^")
    maior, menor, *_ = [*Version(minimo).release, 0]
    teto = f"{maior + 1}" if maior else f"0.{menor + 1}"
    return {f">={minimo}", f"<{teto}"}


def test_requirements_aceita_as_mesmas_versoes_do_pyproject() -> None:
    pyproject = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    esperado = {
        nome.lower(): _faixa(valor if isinstance(valor, str) else valor["version"])
        for nome, valor in pyproject["tool"]["poetry"]["dependencies"].items()
        if nome != "python"
    }
    pedidos = [
        Requirement(linha)
        for linha in (RAIZ / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if linha and not linha.startswith("#")
    ]
    aceito = {p.name.lower(): {str(faixa) for faixa in p.specifier} for p in pedidos}

    assert aceito == esperado
