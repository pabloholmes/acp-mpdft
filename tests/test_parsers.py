"""Testes offline dos parsers, com HTML/JSON montados a partir da estrutura real do portal."""
from acp_mpdft import datajud, jurisdf, noticias
from acp_mpdft.extracao import analisar_texto, eh_tjdft, numeros_cnj

BASE = "https://www.mpdft.mp.br/portal/index.php/comunicacao-menu/sala-de-imprensa/noticias"
PAG = f"{BASE}/noticias-2025-completo"

LISTAGEM = f"""
<html><body>
<nav><a href="/portal/index.php/conhecampdft-menu">Conheça o MPDFT</a></nav>
<div class="blog">
  <h2><a href="{BASE}/noticias-2025/17621-mpdft-deflagra-operacao">MPDFT deflagra operação</a></h2>
  <a href="{BASE}/noticias-2025/17621-mpdft-deflagra-operacao"><img src="x.jpg"></a>
  <h3>Mais notícias...</h3>
  <ol>
    <li><a href="{BASE}/noticias-2025/17602-reveillon-pddc-vistoria">30/12/2025  -  Reveillon: PDDC vistoria estrutura</a></li>
    <li><a href="/portal/index.php/comunicacao-menu/sala-de-imprensa/noticias/noticias-2025/17590-prosus-ajuiza-acp">22/12/2025 - Prosus ajuíza ação contra o DF</a></li>
  </ol>
  <ul class="pagination">
    <li><a href="{PAG}">1</a></li>
    <li><a href="{PAG}?start=1">2</a></li>
    <li><a href="{PAG}?start=2">3</a></li>
    <li><a href="{PAG}?start=1689">Fim</a></li>
  </ul>
</div>
<footer><a href="/portal/index.php/tags/crime">Crime</a></footer>
</body></html>
"""

ARTIGO = """
<html><head><title>MPDFT - MPDFT cobra Justiça para reduzir fila de endoscopia</title></head><body>
<div class="item-page">
 <h1 itemprop="headline">MPDFT cobra Justiça para reduzir fila de endoscopia</h1>
 <dl class="article-info"><dt>Detalhes</dt><dd>Publicado: 26/05/2026 às 9:05</dd></dl>
 <ul class="tags"><li><a href="/portal/index.php/tags/saude">Saúde</a></li>
     <li><a href="/portal/index.php/tags/acao-civil-publica">Ação Civil Pública</a></li></ul>
 <div itemprop="articleBody">
  <p><em>Ação exige plano de ação com metas e execução em até 180 dias</em></p>
  <p>A 4ª Promotoria de Justiça de Defesa da Saúde (Prosus) do Ministério Público do Distrito
  Federal e Territórios (MPDFT) ajuizou, nesta terça-feira (26), uma ação civil pública contra o Distrito Federal, para obrigar o governo local a regularizar o acesso ao exame.</p>
  <p>O MPDFT pede liminar e R$ 2 milhões por danos morais coletivos. A ação se baseia no
  Inquérito Civil nº 08192.225754/2025-391.</p>
  <p>Processo: 0741927-22.2026.8.07.0001</p>
  <p><a href="/portal/images/pdf/acp-endoscopia.pdf">Íntegra da ação</a></p>
  <p>Secretaria de Comunicação<br>(61) 3343-9601</p>
 </div>
</div>
</body></html>
"""


def test_listagem():
    itens = noticias.parse_listagem(LISTAGEM, PAG)
    urls = {i["url"]: i for i in itens}
    assert len(itens) == 3
    assert urls[f"{BASE}/noticias-2025/17602-reveillon-pddc-vistoria"]["data_lista"] == "2025-12-30"
    rel = urls[f"{BASE}/noticias-2025/17590-prosus-ajuiza-acp"]
    assert rel["titulo"] == "Prosus ajuíza ação contra o DF" and rel["id"] == 17590
    assert urls[f"{BASE}/noticias-2025/17621-mpdft-deflagra-operacao"]["titulo"] == "MPDFT deflagra operação"


def test_paginacao():
    assert noticias.proxima_pagina(LISTAGEM, PAG, 0) == f"{PAG}?start=1"
    assert noticias.proxima_pagina(LISTAGEM, f"{PAG}?start=2", 2) == f"{PAG}?start=1689"
    assert noticias.proxima_pagina(LISTAGEM, PAG, 1689) is None


def test_artigo():
    url = f"{BASE}/noticias-2026/18000-mpdft-cobra-justica"
    a = noticias.parse_artigo(ARTIGO, url)
    assert a["id"] == 18000
    assert a["titulo"].startswith("MPDFT cobra Justiça")
    assert a["data_publicacao"] == "2026-05-26" and a["hora_publicacao"] == "9:05"
    assert a["tags"] == "Saúde | Ação Civil Pública"
    assert a["subtitulo"].startswith("Ação exige plano")
    assert a["menciona_acp"] and a["acp_e_ajuizamento"]
    assert a["numeros_cnj_tjdft"] == "0741927-22.2026.8.07.0001"
    assert a["procedimentos_mp"] == "08192.225754/2025-391"
    assert "Prosus" in a["siglas_orgao"]
    assert "4ª Promotoria de Justiça de Defesa da Saúde" in a["promotorias"]
    assert "Distrito Federal" in a["reus_heuristica"]
    assert a["menciona_liminar"] and a["menciona_dano_moral_coletivo"]
    assert "R$ 2 milhões" in a["valores"]
    assert a["links_pdf"].endswith("acp-endoscopia.pdf")
    assert "Secretaria de Comunicação" not in a["texto"]


def test_extracao_variantes():
    assert numeros_cnj("Proc. 07419272220268070001 e 0700318-15.2024.8.07.0006") == [
        "0741927-22.2026.8.07.0001", "0700318-15.2024.8.07.0006"]
    assert eh_tjdft("1032383-23.2026.4.01.3400") is False
    r = analisar_texto("Ações civis públicas", "", "O MPDFT moveu ACPs contra empresas.")
    assert r["menciona_acp"] and r["n_mencoes_acp"] == 2


def test_datajud_achatar():
    fonte = {"numeroProcesso": "07419272220268070001", "grau": "G1",
             "classe": {"codigo": 65, "nome": "Ação Civil Pública Cível"},
             "dataAjuizamento": "20260722000000",
             "orgaoJulgador": {"codigo": 1, "nome": "21ª Vara Cível de Brasília"},
             "assuntos": [[{"codigo": 1156, "nome": "Direito do Consumidor"}]],
             "movimentos": [{"codigo": 26, "nome": "Distribuição", "dataHora": "2026-07-22T10:00:00.000Z"},
                            {"codigo": 332, "nome": "Concessão", "dataHora": "2026-07-25T10:00:00.000Z",
                             "complementosTabelados": [{"nome": "tipo", "descricao": "liminar"}]}]}
    linha, movs = datajud.achatar(fonte)
    assert linha["numero_processo"] == "0741927-22.2026.8.07.0001"
    assert linha["data_ajuizamento"] == "2026-07-22"
    assert linha["assuntos"] == "Direito do Consumidor"
    assert linha["ultimo_movimento"] == "Concessão" and len(movs) == 2
    assert datajud.data_iso("2019-03-01T00:00:00.000Z") == "2019-03-01"


def test_jurisdf_achatar():
    reg = {"uuid": "u1", "processo": "07045438020228070018", "descricaoOrgaoJulgador": "5ª Turma Cível",
           "nomeRelator": "FULANO", "dataPublicacao": "2025-05-02T00:00:00",
           "ementa": "APELAÇÃO. AÇÃO CIVIL PÚBLICA. MINISTÉRIO PÚBLICO. Dano ambiental.",
           "marcadores": {"decisao": ["NEGOU PROVIMENTO"]}}
    r = jurisdf.achatar(reg)
    assert r["processo_cnj"] == "0704543-80.2022.8.07.0018"
    assert r["ementa_menciona_mp"] and r["ementa_menciona_acp"]
    assert r["data_publicacao"] == "2025-05-02" and r["decisao"] == "NEGOU PROVIMENTO"
