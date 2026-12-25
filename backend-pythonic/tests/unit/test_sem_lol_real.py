"""
E345: teste nenhum lê o LoL da máquina, nem o dos 10 clientes.

O lockfile falso existe só na memória, nos caminhos padrão do produto: nada é escrito
na pasta do LoL de ninguém.
"""

import os
import subprocess
import sys
from pathlib import Path

from app.infrastructure.external.lcu_service import LcuService

INTEGRACAO = Path(__file__).resolve().parents[1] / "integration"

# roda aqui e no processo do servidor dos 10 clientes
PLANTAR = """
from pathlib import Path
existe, ler = Path.exists, Path.read_text
def falso(p):
    return p.name == "lockfile" and "League of Legends" in p.as_posix()
Path.exists = lambda p, *a, **k: falso(p) or existe(p, *a, **k)
Path.read_text = lambda p, *a, **k: (
    "LeagueClient:1:1:senha-ficticia:https" if falso(p) else ler(p, *a, **k))
"""


def test_o_lockfile_no_caminho_padrao_nao_e_lido(monkeypatch) -> None:
    monkeypatch.setattr(Path, "exists", Path.exists)
    monkeypatch.setattr(Path, "read_text", Path.read_text)
    exec(PLANTAR, {})

    assert LcuService()._read_lockfile() is None


def test_o_servidor_dos_dez_clientes_tambem_nao_le() -> None:
    codigo = PLANTAR + (
        "import servidor_teste\n"
        "from app.infrastructure.external.lcu_service import LcuService\n"
        "print('LIDO' if LcuService()._read_lockfile() else 'ISOLADO')\n"
    )
    ambiente = {**os.environ, "T_ACEITE": "1", "T_DRAFT": "1", "PYTHONUTF8": "1",
                "PYTHONPATH": os.pathsep.join([str(INTEGRACAO), str(INTEGRACAO.parents[1] / "src")])}

    saida = subprocess.run([sys.executable, "-B", "-c", codigo], env=ambiente, cwd=INTEGRACAO.parent,
                           capture_output=True, text=True, timeout=120, check=True).stdout

    assert saida.split()[-1] == "ISOLADO"
