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
    def __init__(self, extra=None, quebrados=()):
        self.resp = dict(RESP, **(extra or {}))
        self.quebrados = set(quebrados)   # caminhos que devolvem erro 500
        self.invalidados = []

    def get(self, url, **kw):
        chave = unquote(url.replace(pje.API, ""))
        if chave in self.quebrados:
            return 500, "erro interno"
        if chave in self.resp:
            return 200, json.dumps(self.resp[chave])
        return 404, "{}"

    def invalidar(self, metodo, url, corpo=None):
        self.invalidados.append(url)


def test_coletar():
    procs, docs, textos, falhas, situacao = pje.coletar(
        FakeCliente(), ["07336468720208070001", "0000001-00.2019.8.07.0001"])
    assert situacao == "completo" and not falhas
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


def test_falha_do_servidor_no_meio_dos_documentos_marca_o_processo():
    """Erro do servidor na 2ª página de documentos: processo entra marcado, sem lista pela metade."""
    cli = FakeCliente(quebrados={f"processos/{PID}/documentos?page=1"})
    procs, docs, textos, falhas, situacao = pje.coletar(
        cli, ["0733646-87.2020.8.07.0001", "0000001-00.2019.8.07.0001"])
    assert not falhas and len(procs) == 2
    assert procs[0]["consultas_faltantes"] == "documentos" and not docs and not textos
    assert situacao == "completo"


def test_resposta_invalida_sai_do_cache():
    extra = {f"processos/{PID}/dados": {"status": "erro", "messages": ["indisponível"]}}
    cli = FakeCliente(extra=extra)
    procs, _, _, falhas, _ = pje.coletar(cli, ["0733646-87.2020.8.07.0001"])
    # sai do cache (será tentada de novo na próxima execução) e o processo entra marcado
    assert any("/dados" in u for u in cli.invalidados)
    assert not falhas and procs[0]["dados_indisponiveis"]


def test_para_quando_a_fonte_recusa_tudo():
    numeros = [f"{i:07d}-00.2019.8.07.0001" for i in range(40)]
    quebrados = {f"processos?page=0&numeroProcesso={n}" for n in numeros}
    procs, _, _, falhas, situacao = pje.coletar(FakeCliente(quebrados=quebrados), numeros)
    assert situacao == "fonte recusando"
    assert len(falhas) == pje.MAX_FALHAS_SEGUIDAS and not procs


def test_checkpoint_e_limite_de_tempo():
    gravados = []
    numeros = ["0000001-00.2019.8.07.0001"] * 5
    pje.coletar(FakeCliente(), numeros, checkpoint=lambda *a: gravados.append(len(a[0])), a_cada=2)
    assert gravados == [2, 4]
    *_, situacao = pje.coletar(FakeCliente(), numeros, limite_minutos=-1)
    assert situacao == "limite de tempo"


def test_marcadores_de_autoria_e_origem():
    procs, *_ = pje.coletar(FakeCliente(), ["0733646-87.2020.8.07.0001"])
    p = procs[0]
    assert p["mpdft_autor_principal"] and not p["mpdft_com_outros_autores"]
    assert p["ano_numero"] == "2020" and p["nativo_pje"] is True


def test_nao_detalha_classe_fora_do_alvo():
    extra = {"processos?page=0&numeroProcesso=0000002-00.2021.8.07.0001": {
        "result": [{"idProcesso": PID, "numeroProcesso": "0000002-00.2021.8.07.0001",
                    "classe": "PROCEDIMENTO COMUM CÍVEL",
                    "partes": {"poloAtivo": {"nomeParte": "MINISTERIO PUBLICO DO DF E DOS TERRITORIOS"}}}],
        "pageInfo": {"last": 1}}}
    procs, docs, textos, falhas, _ = pje.coletar(FakeCliente(extra=extra), ["0000002-00.2021.8.07.0001"])
    assert procs[0]["autor_mpdft"] and not procs[0]["classe_alvo"] and not docs and not textos


def test_cumprimento_de_sentenca_do_mp_entra():
    extra = {"processos?page=0&numeroProcesso=0000003-00.2018.8.07.0018": {
        "result": [{"idProcesso": PID, "numeroProcesso": "0000003-00.2018.8.07.0018",
                    "classe": "CUMPRIMENTO DE SENTENÇA",
                    "partes": {"poloAtivo": {"nomeParte": "MINISTERIO PUBLICO DO DF E DOS TERRITORIOS"}}}],
        "pageInfo": {"last": 1}}}
    procs, docs, *_ = pje.coletar(FakeCliente(extra=extra), ["0000003-00.2018.8.07.0018"])
    assert procs[0]["classe_alvo"] and procs[0]["fase_cumprimento"] and docs


def test_erro_500_so_nos_dados_cadastrais_nao_derruba_o_processo():
    cli = FakeCliente(quebrados={f"processos/{PID}/dados"})
    procs, docs, textos, falhas, _ = pje.coletar(cli, ["0733646-87.2020.8.07.0001"])
    assert not falhas and procs[0]["dados_indisponiveis"] and docs and textos


def test_403_isolado_nos_dados_nao_derruba_mas_bloqueio_geral_sim():
    class SoDados(FakeCliente):
        def get(self, url, **kw):
            if url.endswith(f"processos/{PID}/dados"):
                return 403, "<html>firewall</html>"
            return super().get(url, **kw)
    procs, _, _, falhas, _ = pje.coletar(SoDados(), ["0733646-87.2020.8.07.0001"])
    assert not falhas and procs[0]["dados_indisponiveis"]

    class Tudo(FakeCliente):
        def get(self, url, **kw):
            return 403, "<html>firewall</html>"
    procs, _, _, falhas, _ = pje.coletar(Tudo(), ["0733646-87.2020.8.07.0001"])
    assert falhas and not procs


def test_erro_de_rede_nos_dados_continua_sendo_falha():
    class Rede(FakeCliente):
        def get(self, url, **kw):
            if url.endswith(f"processos/{PID}/dados"):
                raise RuntimeError("Desisti: ConnectionError")
            return super().get(url, **kw)
    _, _, _, falhas, _ = pje.coletar(Rede(), ["0733646-87.2020.8.07.0001"])
    assert falhas


def test_falha_do_servidor_em_consulta_secundaria_gera_processo_parcial():
    cli = FakeCliente(quebrados={f"processos/{PID}/poloPassivo?page=0", "documentos/s1"})
    procs, docs, textos, falhas, _ = pje.coletar(cli, ["0733646-87.2020.8.07.0001"])
    p = procs[0]
    assert not falhas and p["consultas_faltantes"] == "polo_passivo | texto"
    assert p["polo_passivo"] == "" and docs
    assert any(t["texto"] for t in textos) and any(not t["texto"] for t in textos)
