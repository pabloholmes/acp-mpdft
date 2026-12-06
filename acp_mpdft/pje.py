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
"""
from __future__ import annotations

import json
import logging
import re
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


class PJe:
    def __init__(self, cliente):
        self.c = cliente

    def _json(self, caminho: str) -> dict | None:
        status, texto = self.c.get(API + caminho)
        if status != 200:
            log.warning("PJe HTTP %s em %s", status, caminho[:120])
            return None
        try:
            return json.loads(texto)
        except ValueError:
            log.warning("PJe: resposta não-JSON em %s", caminho[:120])
            return None

    def _paginas(self, caminho: str, max_paginas: int = 40) -> list[dict]:
        itens, pagina = [], 0
        sep = "&" if "?" in caminho else "?"
        while pagina < max_paginas:
            j = self._json(f"{caminho}{sep}page={pagina}")
            if not j:
                break
            itens.extend(j.get("result") or [])
            info = j.get("pageInfo") or {}
            if not info.get("last") or pagina + 1 >= info["last"]:
                break
            pagina += 1
        return itens

    # ------------------------------------------------------------ consultas
    def por_numero(self, numero: str) -> dict | None:
        j = self._json(f"processos?page=0&numeroProcesso={quote(cnj_formatar(numero))}")
        res = (j or {}).get("result") or []
        return res[0] if res else None

    def por_nome(self, nome: str, classe: str, inicio: str, fim: str) -> list[dict]:
        q = (f"processos?nomeParte={quote(nome)}&classeJudicial={quote(classe)}"
             f"&dataAutuacaoInicio={inicio}&dataAutuacaoFim={fim}")
        return self._paginas(q)

    def dados(self, pid: str) -> dict:
        return ((self._json(f"processos/{pid}/dados") or {}).get("result")) or {}

    def polo(self, pid: str, qual: str) -> list[dict]:
        return self._paginas(f"processos/{pid}/{qual}")

    def documentos(self, pid: str) -> list[dict]:
        return self._paginas(f"processos/{pid}/documentos")

    def movimentacoes(self, pid: str, max_paginas: int = 10) -> list[dict]:
        return self._paginas(f"processos/{pid}/movimentacoes", max_paginas=max_paginas)

    def texto_documento(self, id_doc: str) -> str:
        j = self._json(f"documentos/{id_doc}") or {}
        html = (j.get("result") or {}).get("documento")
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
            destino.write_bytes(r.content)
            return True
        log.warning("PDF %s: HTTP %s", id_doc[:12], r.status_code)
        return False


def _nomes(partes: list[dict]) -> str:
    return " | ".join(p.get("nome", "") for p in partes)


def _tipo_doc(desc: str) -> str:
    m = TIPO_DOC_RE.search(desc or "")
    return m.group(1).strip().upper() if m else ""


def _data_doc(desc: str) -> str:
    m = DATA_DOC_RE.match(desc or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""


def coletar(cliente, numeros: list[str], pasta_pdf: Path | None = None, so_mpdft: bool = True,
            n_decisoes: int = 3, max_processos: int | None = None, limite_minutos: float | None = None):
    """Para cada número: partes (identifica o MPDFT como autor), dados, documentos e textos.

    Com limite_minutos, para antes do prazo e devolve o que já coletou; como as respostas
    ficam em cache, a próxima execução passa rápido pelo que já foi baixado e continua.
    Devolve (processos, documentos, textos, completo).
    """
    import time
    fim = time.monotonic() + limite_minutos * 60 if limite_minutos else None
    pje = PJe(cliente)
    processos, documentos, textos = [], [], []
    completo = True
    for i, numero in enumerate(numeros, 1):
        if max_processos and i > max_processos:
            break
        if fim and time.monotonic() > fim:
            log.warning("Limite de tempo atingido: %d de %d processos. Rode de novo para continuar.",
                        i - 1, len(numeros))
            completo = False
            break
        item = pje.por_numero(numero)
        if not item:
            processos.append({"numero_processo": cnj_formatar(numero), "encontrado_pje": False})
            continue
        pid = item["idProcesso"]
        resumo = (item.get("partes") or {}).get("poloAtivo") or {}
        ativo_resumo = resumo.get("nomeParte", "")
        # só busca o polo ativo completo se o MP é o principal ou se há coautores
        ativo = pje.polo(pid, "poloAtivo") if (MPDFT_RE.search(ativo_resumo) or resumo.get("qntOutros")) else []
        autor_mpdft = any(MPDFT_RE.search(p.get("nome", "")) for p in ativo) or bool(MPDFT_RE.search(ativo_resumo))
        linha = {
            "numero_processo": item.get("numeroProcesso"), "encontrado_pje": True, "id_pje": pid,
            "autor_mpdft": autor_mpdft, "classe": item.get("classe"), "assunto_resumo": item.get("assunto"),
            "polo_ativo": _nomes(ativo) or ativo_resumo, "ultima_movimentacao": item.get("ultimaMovimentacao"),
            "arquivado": "Arquivado" in (item.get("ultimaMovimentacao") or ""),
        }
        if so_mpdft and not autor_mpdft:
            processos.append(linha)
            continue

        d = pje.dados(pid)
        passivo = pje.polo(pid, "poloPassivo")
        outros = pje.polo(pid, "outrosInteressados")
        docs = pje.documentos(pid)
        linha.update({
            "data_distribuicao": (d.get("dataDistribuicao") or "")[:10],
            "classe_completa": d.get("classeJudicial"), "assunto": d.get("assunto"),
            "orgao_julgador": d.get("orgaoJulgador"), "jurisdicao": d.get("jurisdicao"),
            "processo_referencia": d.get("numeroProcessoReferencia"),
            "polo_passivo": _nomes(passivo), "n_polo_passivo": len(passivo),
            "outros_interessados": _nomes(o for o in outros if o.get("tipo") != "ADVOGADO") if outros else "",
            "n_documentos": len(docs),
            "processo_fisico_migrado": any(x.get("binario") and "VOLUME" in (x.get("descricao") or "") for x in docs),
        })
        processos.append(linha)

        # documentos: a API lista do mais novo para o mais antigo
        for x in docs:
            documentos.append({"numero_processo": linha["numero_processo"], "id_documento": x.get("id"),
                               "descricao": x.get("descricao"), "tipo": _tipo_doc(x.get("descricao")),
                               "data": _data_doc(x.get("descricao")), "binario": x.get("binario")})
        antigos = list(reversed(docs))
        decisoes = [x for x in antigos if not x.get("binario") and _tipo_doc(x.get("descricao")) == "DECISÃO"][:n_decisoes]
        sentencas = [x for x in antigos if not x.get("binario") and "SENTEN" in _tipo_doc(x.get("descricao"))]
        for x in decisoes + sentencas:
            t = pje.texto_documento(x["id"])
            textos.append({"numero_processo": linha["numero_processo"], "id_documento": x["id"],
                           "tipo": _tipo_doc(x.get("descricao")), "data": _data_doc(x.get("descricao")),
                           "ordem": "primeiras_decisoes" if x in decisoes else "sentenca",
                           "texto": t})
        if pasta_pdf is not None:
            vol1 = [x for x in docs if x.get("binario") and re.search(r"\b1_VOLUME\b", x.get("descricao") or "")]
            for x in vol1[:1]:
                destino = pasta_pdf / f"{linha['numero_processo']}_volume1.pdf"
                if pje.baixar_pdf(x["id"], destino):
                    linha["pdf_volume1"] = str(destino)
        if i % 25 == 0:
            n_mp = sum(1 for p in processos if p.get("autor_mpdft"))
            log.info("PJe: %d/%d processos lidos, %d do MPDFT", i, len(numeros), n_mp)
    return processos, documentos, textos, completo
