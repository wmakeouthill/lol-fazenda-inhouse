"""E357: quem perdeu a conta para outro PC continua sem ela depois de o servidor reiniciar."""

from __future__ import annotations

from tests.integration.conftest import Api

UM, DOIS = "player_a__install_um__s1", "player_a__install_dois__s1"


async def test_e357_o_dono_fica_guardado_e_a_carencia_tem_fim(api: Api) -> None:
    from app.interfaces.grpc.event_emitter import GrpcEventEmitter

    antes = GrpcEventEmitter()
    await antes.claim_account("Ana#BR1", UM)
    await antes.claim_account("Ana#BR1", DOIS)

    depois = GrpcEventEmitter()  # o servidor reiniciado
    await depois.load_owners()
    assert depois.held_elsewhere("Ana#BR1", UM), "o PC abandonado retomaria a conta"
    assert not depois.held_elsewhere("Ana#BR1", DOIS)

    depois._grace_until = 0.0  # o dono não voltou a tempo
    assert not depois.held_elsewhere("Ana#BR1", UM), "ninguém mais conseguiria usar a conta"


async def test_e357_entrar_no_lol_vale_tambem_depois_de_reiniciar(api: Api) -> None:
    from app.interfaces.grpc.event_emitter import GrpcEventEmitter

    antes = GrpcEventEmitter()
    await antes.claim_account("Ana#BR1", UM)
    await antes.claim_account("Ana#BR1", DOIS)
    await antes.lift_eviction("Ana#BR1", UM)

    depois = GrpcEventEmitter()
    await depois.load_owners()

    assert not depois.held_elsewhere("Ana#BR1", UM)
