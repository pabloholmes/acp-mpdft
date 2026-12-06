"""API pública de jurisprudência do TJDFT (JurisDF).

Documentação oficial: POST https://jurisdf.tjdft.jus.br/api/v1/pesquisa
corpo: {"query": str, "pagina": int (desde 0), "tamanho": int,
        "termosAcessorios": [{"campo": ..., "valor": ...}]}
Campos aceitos em termosAcessorios: base, subbase, origem, uuid, identificador,
processo, nomeRelator, nomeRevisor, nomeRelatorDesignado, descricaoOrgaoJulgador,
dataJulgamento, dataPublicacao, descricaoClasseCnj.
Resposta: {"hits": total, "registros": [...], "agregações": ..., "paginação": ...}
"""
from __future__ import annotations

import logging
import re

from .extracao import numeros_cnj

log = logging.getLogger(__name__)

URL = "https://jurisdf.tjdft.jus.br/api/v1/pesquisa"
MP_RE = re.compile(r"minist[ée]rio\s+p[úu]blico|\bMPDFT\b|\bparquet\b", re.I)
ACP_RE = re.compile(r"a[çc](?:[ãa]o|[õo]es)\s+civ(?:il|is)\s+p[úu]blicas?", re.I)


def _texto(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return " | ".join(_texto(x) for x in v)
    if isinstance(v, dict):
        return " | ".join(f"{k}: {_texto(x)}" for k, x in v.items())
    return re.sub(r"<[^>]+>", "", str(v)).strip()


def achatar(reg: dict) -> dict:
    ementa = _texto(reg.get("ementa"))
    marc = reg.get("marcadores") or {}
    decisao = _texto(reg.get("decisao") or (marc.get("decisao") if isinstance(marc, dict) else ""))
    processo = _texto(reg.get("processo"))
    cnjs = numeros_cnj(processo)
    return {
        "uuid": reg.get("uuid"),
        "identificador": reg.get("identificador"),
        "processo": processo,
        "processo_cnj": cnjs[0] if cnjs else "",
        "base": reg.get("base"),
        "subbase": reg.get("subbase"),
        "classe_codigo": reg.get("codigoClasseCnj"),
        "classe": reg.get("descricaoClasseCnj"),
        "orgao_julgador": reg.get("descricaoOrgaoJulgador"),
        "relator": reg.get("nomeRelator"),
        "data_julgamento": _texto(reg.get("dataJulgamento"))[:10],
        "data_publicacao": _texto(reg.get("dataPublicacao"))[:10],
        "ementa_menciona_mp": bool(MP_RE.search(ementa)),
        "ementa_menciona_acp": bool(ACP_RE.search(ementa)),
        "possui_inteiro_teor": reg.get("possuiInteiroTeor"),
        "ementa": ementa,
        "decisao": decisao,
    }


def pesquisar(cliente, consulta: str, filtros: list[tuple[str, str]] | None = None,
              tamanho: int = 40, maximo: int | None = None) -> tuple[list[dict], int]:
    # tamanho: 40 é o máximo aceito pela API (50 ou mais devolve página vazia)
    """Percorre todas as páginas de uma consulta. Devolve (registros, total informado)."""
    termos = [{"campo": c, "valor": v} for c, v in (filtros or [])]
    regs: list[dict] = []
    pagina, total = 0, None
    while True:
        corpo = {"query": consulta, "termosAcessorios": termos, "pagina": pagina, "tamanho": tamanho}
        status, js, texto = cliente.post_json(URL, corpo)
        if status != 200 or js is None:
            raise RuntimeError(f"JurisDF respondeu HTTP {status}: {texto[:300]}")
        if total is None:
            h = js.get("hits")
            total = h.get("value") if isinstance(h, dict) else (h if isinstance(h, int) else None)
            log.info("JurisDF: %s resultados para %r", total, consulta)
        lote = js.get("registros") or []
        if not lote:
            break
        regs.extend(achatar(r) for r in lote)
        log.info("  página %d: %d registros (acumulado %d)", pagina, len(lote), len(regs))
        pagina += 1
        if maximo and len(regs) >= maximo:
            break
        if total is not None and len(regs) >= total:
            break
    return regs, total or len(regs)
