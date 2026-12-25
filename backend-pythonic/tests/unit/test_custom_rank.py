from app.domain.schemas.custom_rank import (
    resolve_custom_rank,
    resolve_custom_rank_camel_case_fields,
    resolve_custom_rank_fields,
)


def test_resolve_custom_rank_respects_boundaries() -> None:
    assert resolve_custom_rank(2099).name == "Fazendeiro Bagre"
    assert resolve_custom_rank(2100).name == "Peao do Curral"
    assert resolve_custom_rank(2700).name == "Capataz do Pasto"
    assert resolve_custom_rank(3600).name == "Rei do Gado"
    assert resolve_custom_rank(4200).name == "Lenda da Fazenda"


def test_resolve_custom_rank_payloads_include_expected_keys() -> None:
    snake_case = resolve_custom_rank_fields(3900)
    camel_case = resolve_custom_rank_camel_case_fields(3900)

    assert snake_case["custom_rank_key"] == "fazendeiro_leao"
    assert snake_case["custom_rank_badge_variant"] == "elite"
    assert camel_case["customRankKey"] == "fazendeiro_leao"
    assert camel_case["customRankName"] == "Fazendeiro Leao"


def test_e451_abaixo_do_primeiro_degrau_fica_no_primeiro() -> None:
    assert resolve_custom_rank(0).name == "Fazendeiro Bagre"
    assert resolve_custom_rank(-1).name == "Fazendeiro Bagre"
