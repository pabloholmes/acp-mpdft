"""Universo PROVISÓRIO de ACPs: junta números de processo de várias fontes parciais.

Por que existe: nenhuma fonte pública online dá a lista completa das ACPs do TJDFT.
- DataJud: o índice público do TJDFT está incompleto (só 254 ACPs/improbidade em dez/2026);
- PJe, busca por nome/CNPJ da parte: só devolve processos ATIVOS (arquivados ficam de fora);
- JurisDF (jurisprudência): só processos que tiveram acórdão no 2º grau;
- notícias do MPDFT: só o que o MP divulgou.

Cada número leva a lista de fontes onde apareceu (colunas fonte_*), para medir o viés depois.
Quando chegar a lista oficial (LAI ao TJDFT), ela substitui este universo.
"""
from __future__ import annotations

import logging

import pandas as pd

from . import jurisdf
from .extracao import cnj_formatar, eh_tjdft, numeros_cnj
from .pje import NOMES_MPDFT, PJe, ErroFonte

log = logging.getLogger(__name__)

CLASSES_PJE = ["AÇÃO CIVIL PÚBLICA", "AÇÃO CIVIL DE IMPROBIDADE ADMINISTRATIVA"]
FONTES = ["datajud", "pje_ativos", "jurisdf", "noticias"]


def _no_periodo(numero: str, ano_ini: str, ano_fim: str) -> bool:
    n = cnj_formatar(numero)
    return len(n) == 25 and eh_tjdft(n) and ano_ini <= n[11:15] <= ano_fim and not n.endswith(".0000")


def de_datajud(caminho) -> list[str]:
    try:
        dj = pd.read_csv(caminho, dtype=str).fillna("")
    except FileNotFoundError:
        return []
    return dj["numero_processo"].tolist()


def de_pje_ativos(cliente, ano_ini: int, ano_fim: int) -> tuple[list[str], list[dict]]:
    """Busca por nome do MPDFT + classe, ano a ano (data de autuação). Só traz processos ativos.

    Como a autuação de processos físicos migrados é a data da migração, busca um pouco além
    do período; o filtro final é pelo ano do número.
    """
    pje = PJe(cliente)
    numeros, falhas = [], []
    for ano in range(ano_ini, ano_fim + 3):
        for nome in NOMES_MPDFT:
            for classe in CLASSES_PJE:
                try:
                    itens = pje.por_nome(nome, classe, f"{ano}-01-01", f"{ano}-12-31")
                except ErroFonte as e:
                    falhas.append({"fonte": "pje_ativos", "consulta": f"{ano} {nome} {classe}", "erro": str(e)[:200]})
                    continue
                numeros += [i.get("numeroProcesso", "") for i in itens]
        log.info("PJe ativos: até %d, %d números", ano, len(set(numeros)))
    return numeros, falhas


CONSULTA_JURISDF = '"ação civil pública" "ministério público do distrito federal"'


def de_jurisdf(cliente, consulta: str = CONSULTA_JURISDF, maximo: int | None = None):
    """Números de processos com ACÓRDÃO que menciona as duas expressões (~9 mil em dez/2026).

    As apelações mantêm o número do processo de origem. Agravos (foro .0000) são descartados
    em montar(). A confirmação de que é ACP do MPDFT é feita depois, no PJe.
    """
    try:
        regs, total = jurisdf.pesquisar(cliente, consulta, filtros=[("base", "acordaos")], maximo=maximo)
    except RuntimeError as e:
        return [], [{"fonte": "jurisdf", "consulta": consulta, "erro": str(e)[:200]}]
    nums = [r["processo_cnj"] for r in regs if r.get("processo_cnj")]
    log.info("JurisDF: %d acórdãos lidos (total informado %s)", len(regs), total)
    falhas = [] if (maximo or total is None or len(regs) >= total) else \
        [{"fonte": "jurisdf", "consulta": consulta, "erro": f"lidos {len(regs)} de {total}"}]
    return nums, falhas


def de_noticias(caminho) -> list[str]:
    try:
        nt = pd.read_csv(caminho, dtype=str).fillna("")
    except FileNotFoundError:
        return []
    out = []
    for v in nt.get("numeros_cnj_tjdft", []):
        out += numeros_cnj(v)
    return out


def montar(por_fonte: dict[str, list[str]], ano_ini: int, ano_fim: int) -> list[dict]:
    """Une as listas, normaliza, filtra pelo ano do número e marca a(s) fonte(s) de cada um."""
    tabela: dict[str, dict] = {}
    for fonte, nums in por_fonte.items():
        for n in nums:
            n = cnj_formatar(n or "")
            if not _no_periodo(n, str(ano_ini), str(ano_fim)):
                continue
            linha = tabela.setdefault(n, {"numero_processo": n, "ano_numero": n[11:15],
                                          **{f"fonte_{f}": False for f in FONTES}})
            linha[f"fonte_{fonte}"] = True
    linhas = sorted(tabela.values(), key=lambda r: r["numero_processo"])
    for r in linhas:
        r["n_fontes"] = sum(r[f"fonte_{f}"] for f in FONTES)
    return linhas


def acumular(novas: list[dict], caminho) -> list[dict]:
    """Junta com a lista acumulada das execuções anteriores: um número que entrou não sai mais.

    Necessário porque o DataJud não é estável (385 registros num dia, 254 no seguinte).
    As marcas de fonte são somadas (OU lógico). Grava o acumulado de volta em `caminho`.
    """
    from pathlib import Path
    caminho = Path(caminho)
    tabela = {r["numero_processo"]: dict(r) for r in novas}
    if caminho.exists():
        antigo = pd.read_csv(caminho, dtype=str).fillna("")
        for r in antigo.to_dict("records"):
            n = r["numero_processo"]
            atual = tabela.setdefault(n, {"numero_processo": n, "ano_numero": n[11:15],
                                          **{f"fonte_{f}": False for f in FONTES}})
            for f in FONTES:
                atual[f"fonte_{f}"] = bool(atual.get(f"fonte_{f}")) or str(r.get(f"fonte_{f}")) == "True"
    linhas = sorted(tabela.values(), key=lambda r: r["numero_processo"])
    for r in linhas:
        r["n_fontes"] = sum(bool(r[f"fonte_{f}"]) for f in FONTES)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_suffix(".tmp")
    pd.DataFrame(linhas).to_csv(tmp, index=False)
    tmp.replace(caminho)
    return linhas
