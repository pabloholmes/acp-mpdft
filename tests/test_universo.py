from acp_mpdft import universo


def test_montar_marca_fontes_e_filtra():
    fontes = {
        "datajud": ["07336468720208070001", "0012271-96.2005.8.07.0001"],   # 2005: fora do período
        "pje_ativos": ["0733646-87.2020.8.07.0001", "0701111-11.2023.8.07.0018"],
        "jurisdf": ["0702222-22.2021.8.07.0000",                            # agravo (2º grau): fora
                    "1032383-23.2026.4.01.3400"],                           # TRF1: fora
        "noticias": ["0701111-11.2023.8.07.0018"],
    }
    linhas = {r["numero_processo"]: r for r in universo.montar(fontes, 2017, 2024)}
    assert set(linhas) == {"0733646-87.2020.8.07.0001", "0701111-11.2023.8.07.0018"}
    a = linhas["0733646-87.2020.8.07.0001"]
    assert a["fonte_datajud"] and a["fonte_pje_ativos"] and not a["fonte_jurisdf"] and a["n_fontes"] == 2
    assert linhas["0701111-11.2023.8.07.0018"]["fonte_noticias"]


def test_acumular_nao_perde_numeros(tmp_path):
    arq = tmp_path / "acum.csv"
    dia1 = universo.montar({"datajud": ["0733646-87.2020.8.07.0001", "0701111-11.2023.8.07.0018"]}, 2017, 2024)
    universo.acumular(dia1, arq)
    dia2 = universo.montar({"jurisdf": ["0701111-11.2023.8.07.0018"]}, 2017, 2024)  # DataJud "esqueceu" um
    linhas = {r["numero_processo"]: r for r in universo.acumular(dia2, arq)}
    assert set(linhas) == {"0733646-87.2020.8.07.0001", "0701111-11.2023.8.07.0018"}
    b = linhas["0701111-11.2023.8.07.0018"]
    assert b["fonte_datajud"] and b["fonte_jurisdf"] and b["n_fontes"] == 2
