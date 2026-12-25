"""
E279: todo aviso publicado no servidor está na tabela `avisos.json`, que diz se ele vai aos apps.

A lista do que o gRPC repassa sai dessa tabela: aviso novo sem decisão falha aqui.
"""

import ast
import json
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "src" / "app"
TABELA = APP / "interfaces" / "grpc" / "avisos.json"


def _texto(no: ast.AST) -> str | None:
    return no.value if isinstance(no, ast.Constant) and isinstance(no.value, str) else None


def _publicados() -> set[str]:
    nomes: set[str] = set()
    nao_resolvidos: list[str] = []
    for arquivo in APP.rglob("*.py"):
        if "generated" in arquivo.parts or arquivo.name == "concurrency.py":
            continue
        arvore = ast.parse(arquivo.read_text("utf-8-sig"))
        for no in ast.walk(arvore):
            if not isinstance(no, ast.Call) or not isinstance(no.func, ast.Attribute):
                continue
            alvo = ast.unparse(no.func.value)
            if no.func.attr == "_broadcast_draft_update":
                # o nome do aviso de draft é montado: draft.<segundo argumento>
                for folha in ast.walk(no.args[1]):
                    if _texto(folha):
                        nomes.add(f"draft.{_texto(folha)}")
                continue
            if no.func.attr not in ("publish", "publish_nowait") or "event_bus" not in alvo:
                continue
            primeiro = no.args[0]
            escrito = ast.unparse(primeiro)
            if _texto(primeiro):
                nomes.add(_texto(primeiro))
            elif escrito.startswith("f'task.{self.name}."):
                nomes.add("task.*")
            elif escrito == "event_name" and arquivo.name == "draft_service.py":
                continue  # coberto por _broadcast_draft_update
            elif escrito.startswith("self._resolve_cancel_event_type("):
                funcao = next(
                    f for f in ast.walk(arvore)
                    if isinstance(f, ast.FunctionDef) and f.name == "_resolve_cancel_event_type"
                )
                nomes.update(
                    _texto(r.value) for r in ast.walk(funcao) if isinstance(r, ast.Return)
                )
            else:
                nao_resolvidos.append(f"{arquivo.name}: {escrito}")
    assert not nao_resolvidos, f"nome de aviso que o teste não sabe ler: {nao_resolvidos}"
    return nomes


def test_todo_aviso_publicado_tem_destino_na_tabela() -> None:
    tabela = json.loads(TABELA.read_text("utf-8"))
    publicados = _publicados()

    assert publicados - set(tabela) == set(), "publicado e fora da tabela"
    assert set(tabela) - publicados == set(), "na tabela e ninguém publica"
    for nome, destino in tabela.items():
        assert isinstance(destino["apps"], bool) and destino["motivo"].strip(), nome


def test_o_repasse_aos_apps_sai_da_tabela() -> None:
    from app.infrastructure.cache.concurrency import event_bus
    from app.interfaces.grpc import event_emitter

    tabela = json.loads(TABELA.read_text("utf-8"))
    assinados: list[str] = []
    original = event_bus.subscribe
    event_bus.subscribe = lambda nome, _: assinados.append(nome)
    try:
        event_emitter.GrpcEventEmitter().subscribe_to_event_bus()
    finally:
        event_bus.subscribe = original

    assert sorted(assinados) == sorted(n for n, d in tabela.items() if d["apps"])
