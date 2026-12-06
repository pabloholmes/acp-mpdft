"""Teste do coletor do PJe com respostas no formato real da API (capturadas em dez/2026)."""
import json
from urllib.parse import unquote

from acp_mpdft import pje

PID = "j8cx"
RESP = {
    "processos?page=0&numeroProcesso=0733646-87.2020.8.07.0001": {
        "result": [{"idProcesso": PID, "numeroProcesso": "0733646-87.2020.8.07.0001",
                    "classe": "AÇÃO CIVIL PÚBLICA", "assunto": "Bancários",
                    "ultimaMovimentacao": "Arquivado Definitivamente (17/06/2022 17:17:52)",
                    "partes": {"poloAtivo": {"nomeParte": "MINISTERIO PUBLICO DO DF E DOS TERRITORIOS"},
                               "poloPassivo": {"nomeParte": "Não definida"}}}],
        "pageInfo": {"current": 1, "last": 1}},
    "processos?page=0&numeroProcesso=0000001-00.2019.8.07.0001": {
        "result": [{"idProcesso": "outro", "numeroProcesso": "0000001-00.2019.8.07.0001",
                    "partes": {"poloAtivo": {"nomeParte": "DEFENSORIA PUBLICA DO DISTRITO FEDERAL"}}}],
        "pageInfo": {"current": 1, "last": 1}},
    f"processos/outro/poloAtivo?page=0": {"result": [{"nome": "DEFENSORIA PUBLICA DO DISTRITO FEDERAL"}],
                                          "pageInfo": {"last": 1}},
    f"processos/{PID}/poloAtivo?page=0": {"result": [{"nome": "MINISTERIO PUBLICO DO DF E DOS TERRITORIOS",
                                                      "tipo": "AUTOR"}], "pageInfo": {"last": 1}},
    f"processos/{PID}/poloPassivo?page=0": {"result": [{"nome": "RICARDO PEREIRA CARVALHO", "tipo": "REU"}],
                                            "pageInfo": {"last": 1}},
    f"processos/{PID}/outrosInteressados?page=0": {"result": [], "pageInfo": {"last": 0}},
    f"processos/{PID}/dados": {"result": {"dataDistribuicao": "2020-10-13T18:08:20.515",
                                          "classeJudicial": "AÇÃO CIVIL PÚBLICA (65)",
                                          "assunto": "DIREITO DO CONSUMIDOR (1156) - Bancários (7752)",
                                          "orgaoJulgador": "6ª Vara Cível de Brasília"}},
    f"processos/{PID}/documentos?page=0": {"result": [
        {"id": "s1", "descricao": "10/05/2021 10:00:00 - SENTENÇA (SENTENÇA)", "binario": False},
        {"id": "c1", "descricao": "23/10/2020 10:56:54 - CERTIDÃO (CERTIDÃO)", "binario": False}],
        "pageInfo": {"last": 2}},
    f"processos/{PID}/documentos?page=1": {"result": [
        {"id": "d1", "descricao": "21/10/2020 12:36:21 - DECISÃO (DECISÃO)", "binario": False},
        {"id": "v1", "descricao": "13/10/2020 17:08:48 - 1_VOLUME (VOLUME)", "binario": True}],
        "pageInfo": {"last": 2}},
    "documentos/d1": {"result": {"documento": "<p>DECISÃO</p><p>Recebo a presente Ação Civil Pública. "
                                              "O MPDFT, por sua Unidade ESPEC, relata...</p>"}},
    "documentos/s1": {"result": {"documento": "<p>SENTENÇA</p><p>Julgo procedente o pedido.</p>"}},
}


class FakeCliente:
    def get(self, url, **kw):
        chave = unquote(url.replace(pje.API, ""))
        if chave in RESP:
            return 200, json.dumps(RESP[chave])
        return 404, "{}"


def test_coletar():
    procs, docs, textos, completo = pje.coletar(FakeCliente(), ["07336468720208070001", "0000001-00.2019.8.07.0001"])
    assert completo
    mp, dp = procs
    assert mp["autor_mpdft"] and mp["arquivado"]
    assert mp["data_distribuicao"] == "2020-10-13" and mp["orgao_julgador"] == "6ª Vara Cível de Brasília"
    assert mp["polo_passivo"] == "RICARDO PEREIRA CARVALHO"
    assert mp["processo_fisico_migrado"] is True
    assert not dp["autor_mpdft"] and "data_distribuicao" not in dp
    assert [d["tipo"] for d in docs] == ["SENTENÇA", "CERTIDÃO", "DECISÃO", "VOLUME"]
    assert docs[2]["data"] == "2020-10-21"
    tipos = {t["ordem"]: t for t in textos}
    assert "ESPEC" in tipos["primeiras_decisoes"]["texto"]
    assert "procedente" in tipos["sentenca"]["texto"]
