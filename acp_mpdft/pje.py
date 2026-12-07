"""Consulta pública do PJe do TJDFT (sistema novo, API JSON).

Mapeado no navegador em dez/2026:
  base: https://pje-consultapublica-api.tjdft.jus.br/v1/
  GET processos?page=N&numeroProcesso=...            -> busca por número (funciona p/ arquivados)
  GET processos?page=N&nomeParte=..&classeJudicial=..&dataAutuacaoInicio=..&dataAutuacaoFim=..
      (a busca por nome só devolve processos ATIVOS: arquivados ficam de fora)
  GET processos/{id}/dados                           -> classe, assunto hierárquico, vara, distribuição
  GET processos/{id}/poloAtivo|poloPassivo|outrosInteressados?page=N
  GET processos/{id}/movimentacoes?page=N
  GET processos/{id}/documentos?page=N               -> só atos do juízo (decisão, despacho, sentença,
                                                        certidão) e, em processos físicos migrados,
                                                        os volumes digitalizados (binario=true)
  GET documentos/{idDoc}                             -> HTML do documento (atos nativos do PJe)
  GET documentos/{idDoc}/download                    -> PDF (exige Content-Type: application/json)

A petição inicial do MP NÃO é pública nos processos nativos do PJe. O substituto é a
primeira decisão (recebimento/liminar), que costuma resumir fatos, pedidos e a promotoria
autora, e a sentença. Em processos físicos migrados, o "1_VOLUME" contém a inicial (PDF
escaneado, exige OCR).

Garantias contra perda de dados:
- nenhuma falha é silenciosa: erro de rede, bloqueio (403/429), resposta inválida ou página
  faltando levantam ErroFonte; o processo vai para a lista de falhas e é tentado de novo na
  próxima execução;
- resposta inválida não entra no cache (não "envenena" execuções futuras);
- um processo só entra nas tabelas quando TODAS as suas consultas deram certo;
- se a fonte começa a recusar tudo (muitas falhas seguidas), a coleta para em vez de
  marcar centenas de processos como falha;
- checkpoint: as tabelas são gravadas a cada N processos.
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from urllib.parse import quote

from bs4 import BeautifulSoup

from .extracao import cnj_formatar

log = logging.getLogger(__name__)

API = "https://pje-consultapublica-api.tjdft.jus.br/v1/"
MPDFT_RE = re.compile(r"MINIST[EÉ]RIO\s+P[UÚ]BLICO\s+DO\s+(DF|DISTRITO\s+FEDERAL)", re.I)
NOMES_MPDFT = ["MINISTERIO PUBLICO DO DF E DOS TERRITORIOS",
               "MINISTERIO PUBLICO DO DISTRITO FEDERAL E DOS TERRITORIOS"]
TIPO_DOC_RE = re.compile(r"\(([^()]+)\)\s*$")
DATA_DOC_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})")
MAX_FALHAS_SEGUIDAS = 15
# ACP, improbidade, ação civil coletiva e CUMPRIMENTO DE SENTENÇA: no PJe a ACP que vai à execução
# mantém o número e troca a classe; descartá-la tiraria justamente as ações em que o MP venceu.
CLASSE_ALVO_RE = re.compile(r"CIVIL\s+P[UÚ]BLICA|IMPROBIDADE|CIVIL\s+COLETIVA|CUMPRIMENTO\s+DE\s+SENTEN", re.I)
CUMPRIMENTO_RE = re.compile(r"CUMPRIMENTO\s+DE\s+SENTEN", re.I)


class ErroFonte(Exception):
    """A fonte não devolveu uma resposta válida (rede, bloqueio, erro do servidor, JSON inválido)."""

    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


class PJe:
    def __init__(self, cliente):
        self.c = cliente

    def _json(self, caminho: str) -> dict:
        url = API + caminho
        try:
            status, texto = self.c.get(url)
        except RuntimeError as e:  # rede ou 5xx: o Cliente já tentou de novo várias vezes
            st = 500 if "HTTP 5" in str(e) else None
            raise ErroFonte(f"rede: {e}", status=st) from e
        try:
            j = json.loads(texto) if status == 200 else None
        except ValueError:
            j = None
        if not isinstance(j, dict) or j.get("status") not in (None, "ok"):
            if hasattr(self.c, "invalidar"):
                self.c.invalidar("GET", url)
            raise ErroFonte(f"HTTP {status} em {caminho[:90]}: {texto[:120]!r}", status=status)
        return j

    def _paginas(self, caminho: str, max_paginas: int = 60) -> list[dict]:
        itens, pagina = [], 0
        sep = "&" if "?" in caminho else "?"
        while True:
            j = self._json(f"{caminho}{sep}page={pagina}")
            itens.extend(j.get("result") or [])
            ultima = (j.get("pageInfo") or {}).get("last") or 0
            if pagina + 1 >= ultima:
                return itens
            pagina += 1
            if pagina >= max_paginas:
                raise ErroFonte(f"mais de {max_paginas} páginas em {caminho[:80]}")

    # ------------------------------------------------------------ consultas
    def por_numero(self, numero: str) -> dict | None:
        """None = o PJe respondeu que o processo não existe na consulta pública."""
        j = self._json(f"processos?page=0&numeroProcesso={quote(cnj_formatar(numero))}")
        res = j.get("result") or []
        return res[0] if res else None

    def por_nome(self, nome: str, classe: str, inicio: str, fim: str) -> list[dict]:
        q = (f"processos?nomeParte={quote(nome)}&classeJudicial={quote(classe)}"
             f"&dataAutuacaoInicio={inicio}&dataAutuacaoFim={fim}")
        return self._paginas(q)

    def dados(self, pid: str) -> dict:
        return self._json(f"processos/{pid}/dados").get("result") or {}

    def polo(self, pid: str, qual: str) -> list[dict]:
        return self._paginas(f"processos/{pid}/{qual}")

    def documentos(self, pid: str) -> list[dict]:
        return self._paginas(f"processos/{pid}/documentos")

    def texto_documento(self, id_doc: str) -> str:
        html = (self._json(f"documentos/{id_doc}").get("result") or {}).get("documento")
        if not html:
            return ""
        return re.sub(r"[ \t]+", " ", BeautifulSoup(html, "lxml").get_text("\n")).strip()

    def baixar_pdf(self, id_doc: str, destino: Path) -> bool:
        if destino.exists() and destino.stat().st_size > 0:
            return True
        self.c._esperar()
        r = self.c.sessao.get(API + f"documentos/{id_doc}/download", timeout=180,
                              headers={"Content-Type": "application/json", "Accept": "application/json"})
        if r.status_code == 200 and r.content[:4] == b"%PDF":
            destino.parent.mkdir(parents=True, exist_ok=True)
            tmp = destino.with_suffix(".part")
            tmp.write_bytes(r.content)
            tmp.replace(destino)  # nunca deixa PDF pela metade com o nome final
            return True
        log.warning("PDF %s: HTTP %s", id_doc[:12], r.status_code)
        return False


def _nomes(partes) -> str:
    return " | ".join(p.get("nome", "") for p in partes)


def _tipo_doc(desc: str) -> str:
    m = TIPO_DOC_RE.search(desc or "")
    return m.group(1).strip().upper() if m else ""


def _data_doc(desc: str) -> str:
    m = DATA_DOC_RE.match(desc or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


def _opcional(func, faltou: list[str], rotulo: str, padrao):
    """Consulta secundária: erro HTTP do servidor (500/503/403 isolado) não derruba o processo,
    só registra o que faltou. Erro de rede (sem código HTTP) continua sendo falha do processo."""
    try:
        return func()
    except ErroFonte as e:
        if e.status is None:
            raise
        log.warning("Consulta secundária '%s' indisponível (HTTP %s)", rotulo, e.status)
        faltou.append(rotulo)
        return padrao


def _um_processo(pje: PJe, numero: str, pasta_pdf: Path | None, so_mpdft: bool, n_decisoes: int):
    """Consulta tudo de um processo. Ou devolve tudo, ou levanta ErroFonte (nada pela metade)."""
    item = pje.por_numero(numero)
    if not item:
        return {"numero_processo": cnj_formatar(numero), "encontrado_pje": False}, [], []
    pid = item["idProcesso"]
    resumo = (item.get("partes") or {}).get("poloAtivo") or {}
    ativo_resumo = resumo.get("nomeParte", "")
    # só busca o polo ativo completo se o MP é o principal ou se há coautores
    ativo = pje.polo(pid, "poloAtivo") if (MPDFT_RE.search(ativo_resumo) or resumo.get("qntOutros")) else []
    autor_mpdft = any(MPDFT_RE.search(p.get("nome", "")) for p in ativo) or bool(MPDFT_RE.search(ativo_resumo))
    num = item.get("numeroProcesso") or ""
    linha = {
        "numero_processo": num, "encontrado_pje": True, "id_pje": pid,
        "ano_numero": num[11:15],
        # PJe numera os processos nativos a partir de 07xxxxx; os demais são físicos migrados
        "nativo_pje": num.startswith("07"),
        "autor_mpdft": autor_mpdft,
        "mpdft_autor_principal": bool(MPDFT_RE.search(ativo_resumo)),
        # há outros autores além do MP (ex.: sindicato + MP, DF + MP)
        "mpdft_com_outros_autores": bool(autor_mpdft and (len(ativo) > 1 or resumo.get("qntOutros"))),
        "classe": item.get("classe"), "assunto_resumo": item.get("assunto"),
        "polo_ativo": _nomes(ativo) or ativo_resumo, "ultima_movimentacao": item.get("ultimaMovimentacao"),
        "arquivado": "Arquivado" in (item.get("ultimaMovimentacao") or ""),
    }
    linha["classe_alvo"] = bool(CLASSE_ALVO_RE.search(item.get("classe") or ""))
    linha["fase_cumprimento"] = bool(CUMPRIMENTO_RE.search(item.get("classe") or ""))
    # só detalha ACP/improbidade do MPDFT (as outras fontes trazem algum ruído)
    if so_mpdft and not (autor_mpdft and linha["classe_alvo"]):
        return linha, [], []

    # Os dados cadastrais (vara, assunto, distribuição) são o único endpoint que já falhou de forma
    # persistente num processo isolado (HTTP 500 e, depois, 403 do firewall do tribunal) enquanto
    # todo o resto respondia. Nesse caso o processo entra com o resto e fica marcado. Erro de rede
    # (sem código HTTP) continua derrubando o processo; bloqueio geral também, porque aí a primeira
    # consulta (por número) já falha.
    faltou: list[str] = []
    d = _opcional(lambda: pje.dados(pid), faltou, "dados", {})
    passivo = _opcional(lambda: pje.polo(pid, "poloPassivo"), faltou, "polo_passivo", [])
    outros = _opcional(lambda: pje.polo(pid, "outrosInteressados"), faltou, "outros_interessados", [])
    docs = _opcional(lambda: pje.documentos(pid), faltou, "documentos", [])
    linha["dados_indisponiveis"] = "dados" in faltou
    linha.update({
        "data_distribuicao": (d.get("dataDistribuicao") or "")[:10],
        "classe_completa": d.get("classeJudicial"), "assunto": d.get("assunto"),
        "orgao_julgador": d.get("orgaoJulgador"), "jurisdicao": d.get("jurisdicao"),
        "processo_referencia": d.get("numeroProcessoReferencia"),
        "polo_passivo": _nomes(passivo), "n_polo_passivo": len(passivo),
        "outros_interessados": _nomes(o for o in outros if o.get("tipo") != "ADVOGADO"),
        "n_documentos": len(docs),
        "processo_fisico_migrado": any(x.get("binario") and "VOLUME" in (x.get("descricao") or "") for x in docs),
    })
    documentos = [{"numero_processo": linha["numero_processo"], "id_documento": x.get("id"),
                   "descricao": x.get("descricao"), "tipo": _tipo_doc(x.get("descricao")),
                   "data": _data_doc(x.get("descricao")), "binario": x.get("binario")} for x in docs]
    # a API lista do mais novo para o mais antigo
    antigos = list(reversed(docs))
    decisoes = [x for x in antigos if not x.get("binario") and _tipo_doc(x.get("descricao")) == "DECISÃO"][:n_decisoes]
    sentencas = [x for x in antigos if not x.get("binario") and "SENTEN" in _tipo_doc(x.get("descricao"))]
    textos = []
    for x in decisoes + sentencas:
        textos.append({"numero_processo": linha["numero_processo"], "id_documento": x["id"],
                       "tipo": _tipo_doc(x.get("descricao")), "data": _data_doc(x.get("descricao")),
                       "ordem": "primeiras_decisoes" if x in decisoes else "sentenca",
                       "texto": _opcional(lambda: pje.texto_documento(x["id"]), faltou, "texto", "")})
    linha["n_textos"] = len(textos)
    linha["consultas_faltantes"] = " | ".join(dict.fromkeys(faltou))  # vazio = processo completo
    if pasta_pdf is not None:
        vol1 = [x for x in docs if x.get("binario") and re.search(r"\b1_VOLUME\b", x.get("descricao") or "")]
        for x in vol1[:1]:
            destino = pasta_pdf / f"{linha['numero_processo']}_volume1.pdf"
            linha["pdf_volume1"] = str(destino) if pje.baixar_pdf(x["id"], destino) else "FALHOU"
    return linha, documentos, textos


def coletar(cliente, numeros: list[str], pasta_pdf: Path | None = None, so_mpdft: bool = True,
            n_decisoes: int = 3, max_processos: int | None = None, limite_minutos: float | None = None,
            checkpoint=None, a_cada: int = 100):
    """Para cada número: partes (identifica o MPDFT como autor), dados, documentos e textos.

    Devolve (processos, documentos, textos, falhas, situacao), em que situacao é
    "completo", "limite de tempo" ou "fonte recusando". Como as respostas boas ficam em cache,
    rodar de novo passa rápido pelo que já foi baixado e tenta outra vez as falhas.
    `checkpoint(processos, documentos, textos, falhas)` é chamado a cada `a_cada` processos.
    """
    fim = time.monotonic() + limite_minutos * 60 if limite_minutos else None
    pje = PJe(cliente)
    processos, documentos, textos, falhas = [], [], [], []
    situacao, seguidas = "completo", 0
    for i, numero in enumerate(numeros, 1):
        if max_processos and i > max_processos:
            break
        if fim and time.monotonic() > fim:
            situacao = "limite de tempo"
            log.warning("Limite de tempo: parei em %d de %d processos.", i - 1, len(numeros))
            break
        try:
            linha, docs, txts = _um_processo(pje, numero, pasta_pdf, so_mpdft, n_decisoes)
        except ErroFonte as e:
            falhas.append({"numero_processo": cnj_formatar(numero), "erro": str(e)[:300]})
            seguidas += 1
            log.warning("Falha em %s: %s", numero, e)
            if seguidas >= MAX_FALHAS_SEGUIDAS:
                situacao = "fonte recusando"
                log.error("%d falhas seguidas: a fonte parece estar bloqueando ou fora do ar. Parei.", seguidas)
                break
            continue
        seguidas = 0
        processos.append(linha)
        documentos.extend(docs)
        textos.extend(txts)
        if i % a_cada == 0:
            n_mp = sum(1 for p in processos if p.get("autor_mpdft"))
            log.info("PJe: %d/%d processos, %d do MPDFT, %d falhas", i, len(numeros), n_mp, len(falhas))
            if checkpoint:
                checkpoint(processos, documentos, textos, falhas)
    return processos, documentos, textos, falhas, situacao
