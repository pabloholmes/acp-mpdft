"""Expressões regulares e heurísticas para extrair informação do texto das notícias.

Tudo aqui é heurístico: os campos servem para triagem e codificação, não
substituem a leitura. Os trechos (trechos_acp) existem justamente para a
codificação manual.
"""
from __future__ import annotations

import re
import unicodedata

# Número único CNJ: NNNNNNN-DD.AAAA.J.TR.OOOO
CNJ_RE = re.compile(r"\b(\d{7})-?(\d{2})\.?(\d{4})\.?(\d)\.?(\d{2})\.?(\d{4})\b")
# Número de procedimento do MPDFT (ex.: 08192.225754/2025-391, 08190.046402/17-30)
PROCED_MP_RE = re.compile(r"\b\d{5}\.\d{6}/\d{2,4}-\d{2,3}\b")

ACP_RE = re.compile(r"a[çc](?:[ãa]o|[õo]es)\s+civ(?:il|is)\s+p[úu]blicas?|\bACPs?\b", re.I)
IMPROBIDADE_RE = re.compile(r"improbidade", re.I)
AJUIZAMENTO_RE = re.compile(
    r"\b(ajuiz(?:ou|a|aram|ada|ado|amento)|ajuíza|ingress(?:ou|a|aram)\s+com|prop(?:ôs|õe|useram)|"
    r"mov(?:eu|e|ida)|acion(?:ou|a)|entr(?:ou|a)\s+com|ofereceu|apresentou)\b", re.I)
LIMINAR_RE = re.compile(r"\b(liminar|tutela\s+(?:de\s+urgência|antecipada|provisória)|cautelar)\b", re.I)
SENTENCA_RE = re.compile(r"\b(senten[çc]a|julg(?:ou|a)\s+procedente|condena(?:ção|do|da|r)|acórdão)\b", re.I)
ACORDO_RE = re.compile(r"\b(TAC|termo\s+de\s+ajustamento|acordo)\b", re.I)
DANO_MORAL_COLETIVO_RE = re.compile(r"danos?\s+mora(?:l|is)\s+coletivos?", re.I)
VALOR_RE = re.compile(r"R\$\s?[\d.]+(?:,\d+)?(?:\s+(?:milhões|milhão|bilhões|bilhão|mil)\b)?", re.I)

# "4ª Promotoria de Justiça de Defesa da Saúde (Prosus)"
PROMOTORIA_RE = re.compile(
    r"((?:\d+ª\s+)?(?:Promotoria|Procuradoria|Unidade\s+Especial|Núcleo|Grupo)\s+"
    r"(?:de\s+Justiça\s+)?[^()\n.;]{3,140}?)\s*\(([A-Za-zÀ-ú/\-]{2,15})\)")
# Siglas mais comuns de promotorias especializadas do MPDFT (lista aberta, só para reforço)
SIGLAS_CONHECIDAS = [
    "Prourb", "Prosus", "Prodecon", "Prodema", "Prodep", "PDDC", "Proeduc", "Profide",
    "Proreg", "Prodide", "Promai", "Prodemp", "Prodet", "Prohidep", "Pdij", "PJIJ",
    "Profaz", "Promotoria da Infância", "Espec", "NED", "Ncap", "Gaeco", "Nucrim",
]
SIGLAS_RE = re.compile(r"\b(" + "|".join(re.escape(s) for s in SIGLAS_CONHECIDAS) + r")\b")

REU_RE = re.compile(
    r"\b(?:contra|em\s+face\s+d[oae]s?)\s+((?:o|a|os|as)\s+)?([A-ZÁÉÍÓÚÂÊÔÃÕÇ][^.;:]{2,90}?)(?=[,.;:]|\s+(?:para|por|que|pedindo|com\s+pedido|a\s+fim)\b)")

SENTENCA_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÂÊÔ“\"])")


def sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def numeros_cnj(texto: str) -> list[str]:
    """Devolve os números CNJ formatados, sem repetição, na ordem em que aparecem."""
    vistos: list[str] = []
    for m in CNJ_RE.finditer(texto or ""):
        n = "{}-{}.{}.{}.{}.{}".format(*m.groups())
        if n not in vistos:
            vistos.append(n)
    return vistos


def cnj_digitos(n: str) -> str:
    return re.sub(r"\D", "", n or "")


def cnj_formatar(digitos: str) -> str:
    d = cnj_digitos(digitos)
    if len(d) != 20:
        return digitos
    return f"{d[:7]}-{d[7:9]}.{d[9:13]}.{d[13]}.{d[14:16]}.{d[16:]}"


def eh_tjdft(n: str) -> bool:
    d = cnj_digitos(n)
    return len(d) == 20 and d[13] == "8" and d[14:16] == "07"


def frases(texto: str) -> list[str]:
    return [f.strip() for f in SENTENCA_SPLIT_RE.split(texto or "") if f.strip()]


def promotorias(texto: str) -> tuple[list[str], list[str]]:
    nomes, siglas = [], []
    for m in PROMOTORIA_RE.finditer(texto or ""):
        nome = re.sub(r"\s+", " ", m.group(1)).strip()
        sig = m.group(2)
        if nome not in nomes:
            nomes.append(nome)
        if sig not in siglas:
            siglas.append(sig)
    for m in SIGLAS_RE.finditer(texto or ""):
        if m.group(1) not in siglas:
            siglas.append(m.group(1))
    return nomes, siglas


def analisar_texto(titulo: str, subtitulo: str, corpo: str) -> dict:
    """Campos derivados de uma notícia. Não decide se é ACP: marca indícios."""
    texto = " ".join(t for t in (titulo, subtitulo, corpo) if t)
    fr = frases(texto)
    frases_acp = [f for f in fr if ACP_RE.search(f)]
    nomes, siglas = promotorias(texto)

    reus = []
    for f in frases_acp:
        for m in REU_RE.finditer(f):
            r = m.group(2).strip()
            if r not in reus:
                reus.append(r)

    cnjs = numeros_cnj(texto)
    return {
        "menciona_acp": bool(ACP_RE.search(texto)),
        "n_mencoes_acp": len(ACP_RE.findall(texto)),
        "acp_e_ajuizamento": any(AJUIZAMENTO_RE.search(f) for f in frases_acp),
        "menciona_improbidade": bool(IMPROBIDADE_RE.search(texto)),
        "menciona_liminar": bool(LIMINAR_RE.search(texto)),
        "menciona_sentenca": bool(SENTENCA_RE.search(texto)),
        "menciona_acordo_tac": bool(ACORDO_RE.search(texto)),
        "menciona_dano_moral_coletivo": bool(DANO_MORAL_COLETIVO_RE.search(texto)),
        "valores": " | ".join(dict.fromkeys(VALOR_RE.findall(texto))),
        "numeros_cnj": " | ".join(cnjs),
        "numeros_cnj_tjdft": " | ".join(n for n in cnjs if eh_tjdft(n)),
        "procedimentos_mp": " | ".join(dict.fromkeys(PROCED_MP_RE.findall(texto))),
        "promotorias": " | ".join(nomes),
        "siglas_orgao": " | ".join(siglas),
        "reus_heuristica": " | ".join(reus),
        "trechos_acp": " ¶ ".join(frases_acp[:6]),
    }
