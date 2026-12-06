"""API Pública do DataJud (CNJ), índice do TJDFT.

Atenção: o DataJud traz metadados (classe, assuntos, órgão julgador, datas,
movimentos), mas NÃO traz as partes. Por isso ele não diz, sozinho, quais ACPs
são do MPDFT; para isso use o cruzamento com os números citados nas notícias.

A chave pública fica em https://datajud-wiki.cnj.jus.br/api-publica/acesso e
pode mudar. Defina-a na variável de ambiente DATAJUD_API_KEY.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime

from .extracao import cnj_digitos, cnj_formatar

log = logging.getLogger(__name__)

URL = "https://api-publica.datajud.cnj.jus.br/api_publica_tjdft/_search"
# Chave pública divulgada pelo CNJ (confira a vigente na wiki do DataJud).
CHAVE_PADRAO = "cDZHYzlZa0JadVREZDJCendQbXY6SkJlTzNjLV9TRENyQk1RdnFKZGRQdw=="

# Tabelas Processuais Unificadas (CNJ)
CLASSES = {
    65: "Ação Civil Pública Cível",
    64: "Ação Civil de Improbidade Administrativa",
}


def _cabecalho() -> dict:
    chave = os.environ.get("DATAJUD_API_KEY", CHAVE_PADRAO)
    return {"Authorization": f"APIKey {chave}"}


def data_iso(valor: str | None) -> str:
    """O DataJud mistura formatos ('20200101000000', '2020-01-01T00:00:00.000Z')."""
    if not valor:
        return ""
    v = str(valor)
    for fmt, n in (("%Y%m%d%H%M%S", 14), ("%Y-%m-%dT%H:%M:%S", 19), ("%Y-%m-%d", 10), ("%Y%m%d", 8)):
        try:
            return datetime.strptime(v[:n], fmt).date().isoformat()
        except ValueError:
            continue
    return v


def achatar(fonte: dict) -> tuple[dict, list[dict]]:
    """Converte um documento do DataJud em (linha do processo, linhas de movimentos)."""
    classe = fonte.get("classe") or {}
    orgao = fonte.get("orgaoJulgador") or {}
    assuntos = fonte.get("assuntos") or []
    # assuntos às vezes vêm aninhados em listas
    planos = []
    for a in assuntos:
        planos.extend(a if isinstance(a, list) else [a])
    movs = sorted(fonte.get("movimentos") or [], key=lambda m: m.get("dataHora") or "")
    numero = cnj_formatar(fonte.get("numeroProcesso", ""))
    linha = {
        "numero_processo": numero,
        # ano do número CNJ = ano em que a ação foi proposta. Em processos físicos migrados para
        # o PJe, o DataJud registra como "dataAjuizamento" a data da migração (ex.: 2018).
        "ano_numero": numero[11:15] if len(numero) == 25 else "",
        "grau": fonte.get("grau"),
        "classe_codigo": classe.get("codigo"),
        "classe_nome": classe.get("nome"),
        "data_ajuizamento": data_iso(fonte.get("dataAjuizamento")),
        "orgao_julgador": orgao.get("nome"),
        "orgao_julgador_codigo": orgao.get("codigo"),
        "municipio_ibge": orgao.get("codigoMunicipioIBGE"),
        "assuntos": " | ".join(str(a.get("nome")) for a in planos if isinstance(a, dict)),
        "assuntos_codigos": " | ".join(str(a.get("codigo")) for a in planos if isinstance(a, dict)),
        "sistema": (fonte.get("sistema") or {}).get("nome"),
        "formato": (fonte.get("formato") or {}).get("nome"),
        "nivel_sigilo": fonte.get("nivelSigilo"),
        "n_movimentos": len(movs),
        "primeiro_movimento": movs[0].get("nome") if movs else "",
        "ultimo_movimento": movs[-1].get("nome") if movs else "",
        "data_ultimo_movimento": data_iso(movs[-1].get("dataHora")) if movs else "",
        "atualizado_em": fonte.get("dataHoraUltimaAtualizacao"),
    }
    linhas_mov = []
    for m in movs:
        compl = m.get("complementosTabelados") or []
        linhas_mov.append({
            "numero_processo": numero,
            "grau": fonte.get("grau"),
            "data_hora": m.get("dataHora"),
            "codigo": m.get("codigo"),
            "nome": m.get("nome"),
            "complementos": " | ".join(f"{c.get('nome')}: {c.get('descricao')}" for c in compl
                                       if isinstance(c, dict)),
        })
    return linha, linhas_mov


def buscar_por_classe(cliente, classes: list[int], desde: str | None = None, ate: str | None = None,
                      tamanho: int = 1000, maximo: int | None = None):
    """Todas as ACPs (classes indicadas) do TJDFT, paginando com search_after.

    O período é filtrado aqui, pelo ANO DO NÚMERO CNJ (ano da propositura), e não por
    dataAjuizamento: nos processos físicos migrados para o PJe esse campo traz a data da
    migração. Só o ano de `desde`/`ate` é usado.
    """
    processos, movimentos = [], []
    vistos: set[str] = set()
    search_after = None
    total_lidos, total_informado, erro = 0, None, ""
    while True:
        corpo = {
            "size": tamanho,
            "track_total_hits": True,
            "query": {"bool": {"must": [{"terms": {"classe.codigo": classes}}]}},
            "sort": [{"@timestamp": {"order": "asc"}}],
        }
        if search_after:
            corpo["search_after"] = search_after
        try:
            status, js, texto = cliente.post_json(URL, corpo, headers=_cabecalho(), cachear=False)
        except RuntimeError as e:
            status, js, texto = 0, None, str(e)
        if status != 200 or not js:
            # não joga fora o que já veio: devolve parcial e registra o erro
            erro = f"HTTP {status}: {texto[:300]}"
            log.error("DataJud parou com erro após %d documentos: %s", total_lidos, erro)
            break
        hits = js.get("hits", {}).get("hits", [])
        if total_informado is None:
            tot = js.get("hits", {}).get("total", {})
            total_informado = tot.get("value") if isinstance(tot, dict) else tot
            log.info("DataJud: %s documentos (processo × grau) nas classes %s", total_informado, classes)
        if not hits:
            break
        for h in hits:
            fonte = h.get("_source", {})
            chave = f"{fonte.get('numeroProcesso')}|{fonte.get('grau')}|{h.get('_id')}"
            if chave in vistos:
                continue
            vistos.add(chave)
            linha, movs = achatar(fonte)
            a = linha["ano_numero"]
            if (desde and a and a < desde[:4]) or (ate and a and a > ate[:4]):
                continue
            processos.append(linha)
            movimentos.extend(movs)
        total_lidos += len(hits)
        log.info("  lidos %d (mantidos no período %d)", total_lidos, len(processos))
        if maximo and total_lidos >= maximo:
            break
        search_after = hits[-1].get("sort")
        if not search_after:
            break
    conferencia = {"total_informado": total_informado, "documentos_lidos": len(vistos),
                   "no_periodo": len(processos), "erro": erro,
                   "completo": not erro and not maximo and total_informado == len(vistos)}
    return processos, movimentos, conferencia


def buscar_por_numeros(cliente, numeros: list[str], lote: int = 50):
    """Metadados de processos específicos (ex.: números citados nas notícias)."""
    digs = list(dict.fromkeys(cnj_digitos(n) for n in numeros if len(cnj_digitos(n)) == 20))
    processos, movimentos = [], []
    for i in range(0, len(digs), lote):
        parte = digs[i:i + lote]
        corpo = {"size": len(parte) * 3,
                 "query": {"bool": {"should": [{"match": {"numeroProcesso": d}} for d in parte],
                                    "minimum_should_match": 1}}}
        status, js, texto = cliente.post_json(URL, corpo, headers=_cabecalho())
        if status != 200 or not js:
            log.error("DataJud HTTP %s: %s", status, texto[:300])
            continue
        for h in js.get("hits", {}).get("hits", []):
            linha, movs = achatar(h.get("_source", {}))
            processos.append(linha)
            movimentos.extend(movs)
        log.info("DataJud por número: %d/%d", min(i + lote, len(digs)), len(digs))
    return processos, movimentos
