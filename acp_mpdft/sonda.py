"""Sonda: verifica, sem coletar nada, o que as fontes respondem a partir de onde o código roda.

Serve para decidir como escrever o coletor do PJe: mostra se a página abre,
quais campos o formulário de consulta tem (nome da parte, classe judicial...),
se há captcha e quais opções de classe existem. Grava o HTML para inspeção.
"""
from __future__ import annotations

import re
from pathlib import Path

from bs4 import BeautifulSoup

ALVOS = {
    "pje_api": "https://pje-consultapublica-api.tjdft.jus.br/v1/processos?page=0&numeroProcesso=0733646-87.2020.8.07.0001",
    "tjdft_acp_fisicos": "https://cache-internet.tjdft.jus.br/csp/sistj/consultaAcaoCivilPublica.csp",
    "mpdft_noticias": "https://www.mpdft.mp.br/portal/index.php/comunicacao-menu/sala-de-imprensa/noticias",
    "jurisdf": "https://jurisdf.tjdft.jus.br/",
    "datajud": "https://api-publica.datajud.cnj.jus.br/",
}
CAPTCHA_RE = re.compile(r"captcha|recaptcha|hcaptcha|g-recaptcha|turnstile|texto da imagem", re.I)


def descrever(html: str) -> list[str]:
    sopa = BeautifulSoup(html, "lxml")
    linhas = []
    titulo = sopa.title.get_text(strip=True) if sopa.title else ""
    linhas.append(f"título: {titulo!r}")
    achados = sorted(set(m.group(0).lower() for m in CAPTCHA_RE.finditer(html)))
    linhas.append(f"indícios de captcha: {achados or 'nenhum'}")
    for f in sopa.find_all("form"):
        linhas.append(f"form id={f.get('id')!r} action={f.get('action')!r} method={f.get('method')!r}")
        for el in f.find_all(["input", "select", "textarea"]):
            nome = el.get("name") or el.get("id")
            if not nome or el.get("type") == "hidden" and "ViewState" not in nome:
                continue
            rotulo = ""
            if el.get("id"):
                lab = sopa.find("label", attrs={"for": el["id"]})
                rotulo = lab.get_text(" ", strip=True) if lab else ""
            extra = ""
            if el.name == "select":
                opcoes = [o.get_text(" ", strip=True) for o in el.find_all("option")]
                acp = [o for o in opcoes if re.search(r"civil p[úu]blica", o, re.I)]
                extra = f" opções={len(opcoes)} acp={acp[:5]}"
            linhas.append(f"   {el.name} type={el.get('type')!r} name={nome!r} rótulo={rotulo!r}{extra}")
    textos = [t.get_text(" ", strip=True) for t in sopa.find_all(["label", "span", "legend"])]
    interessantes = [t for t in textos if re.search(r"parte|classe|assunto|data|autua|documento", t, re.I)]
    linhas.append(f"rótulos relevantes: {sorted(set(interessantes))[:40]}")
    return linhas


def rodar(cliente, pasta: Path) -> str:
    pasta.mkdir(parents=True, exist_ok=True)
    saida = []
    for nome, url in ALVOS.items():
        saida.append(f"\n=== {nome}: {url}")
        try:
            status, html = cliente.get(url, cachear=False)
        except Exception as e:  # noqa: BLE001 - queremos registrar qualquer falha
            saida.append(f"FALHOU: {type(e).__name__}: {e}")
            continue
        saida.append(f"HTTP {status}, {len(html)} caracteres")
        (pasta / f"sonda_{nome}.html").write_text(html, encoding="utf-8")
        if html.lstrip().startswith("<") and nome not in ("datajud", "pje_api"):
            saida.extend(descrever(html))
        else:
            saida.append(html[:300])
    texto = "\n".join(saida)
    (pasta / "sonda_resumo.txt").write_text(texto, encoding="utf-8")
    return texto
