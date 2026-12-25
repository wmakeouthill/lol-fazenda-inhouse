"""E291: a lista de administradores é só a do banco; nenhum nome vem escrito no código."""

from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "src" / "app"


def test_e291_o_codigo_nao_cadastra_administrador() -> None:
    escrevem = [
        arquivo.name
        for arquivo in APP.rglob("*.py")
        if '"special_users": ' in arquivo.read_text("utf-8-sig")
    ]
    assert escrevem == []
