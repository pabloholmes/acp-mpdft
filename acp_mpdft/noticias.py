"""Coleta das notícias do portal do MPDFT (Sala de Imprensa).

Estrutura do portal (Joomla), verificada em dez/2026:
- arquivo anual: .../sala-de-imprensa/noticias/noticias-AAAA-completo  (paginado com ?start=N)
  cada página traz um destaque + lista "Mais notícias" com "dd/mm/aaaa - Título"
- notícia: .../noticias/noticias-AAAA/NNNNN-slug  (às vezes sem o segmento do ano)
  com "Publicado: dd/mm/aaaa às hh:mm", tags em /portal/index.php/tags/<slug>,
  subtítulo em itálico e, com frequência, "Processo: <número CNJ>" no fim.
"""
from __future__ import annotations

import logging
import re
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

from .extracao import analisar_texto

log = logging.getLogger(__name__)

BASE = "https://www.mpdft.mp.br/portal/index.php/comunicacao-menu/sala-de-imprensa/noticias"
ARTIGO_RE = re.compile(r"/sala-de-imprensa/noticias/(?:[^/?#]+/)?(\d+)-[^/?#]+$")
DATA_TITULO_RE = re.compile(r"^\s*(\d{2}/\d{2}/\d{2,4})\s*[-–]\s*(.+)$", re.S)
PUBLICADO_RE = re.compile(r"Publicado:\s*(\d{2}/\d{2}/\d{4})(?:\s*às\s*(\d{1,2}:\d{2}))?")

# Pré-filtro de títulos: barato, propositalmente amplo. Use --todas para dispensá-lo.
FILTRO_TITULO = re.compile(
    r"a[çc](?:[ãa]o|[õo]es)|\bACP|ajuiz|aciona|justi[çc]a|liminar|decis[ãa]o|senten[çc]a|"
    r"conden|obt[ée]m|pede|requer|cobra|tjdft|improbidade|suspens|anula|proib|obriga|garant",
    re.I)


def url_arquivo(ano: int) -> str:
    return f"{BASE}/noticias-{ano}-completo"


def urls_candidatas(ano: int) -> list[str]:
    """O arquivo 'completo' existe nos anos recentes; nos antigos, a categoria do ano."""
    return [f"{BASE}/noticias-{ano}-completo", f"{BASE}/noticias-{ano}"]


def _limpo(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _data_iso(d: str) -> str:
    dia, mes, ano = d.split("/")
    if len(ano) == 2:
        ano = "20" + ano
    return f"{ano}-{mes}-{dia}"


def parse_listagem(html: str, url_pagina: str) -> list[dict]:
    """Itens de notícia de uma página de arquivo. Ignora menus, paginação e rodapé."""
    sopa = BeautifulSoup(html, "lxml")
    itens: dict[str, dict] = {}
    for a in sopa.find_all("a", href=True):
        href = urljoin(url_pagina, a["href"]).split("#")[0]
        caminho = urlparse(href).path
        m = ARTIGO_RE.search(caminho)
        if not m or urlparse(href).query:
            continue
        texto = _limpo(a.get_text(" "))
        md = DATA_TITULO_RE.match(texto)
        data = _data_iso(md.group(1)) if md else ""
        titulo = _limpo(md.group(2)) if md else texto
        atual = itens.get(href)
        # o mesmo link pode aparecer na imagem e no título: fica a versão mais informativa
        if atual is None or (data and not atual["data_lista"]) or len(titulo) > len(atual["titulo"]):
            itens[href] = {"id": int(m.group(1)), "url": href, "data_lista": data or (atual or {}).get("data_lista", ""),
                           "titulo": titulo or (atual or {}).get("titulo", "")}
    return [i for i in itens.values() if i["titulo"]]


def proxima_pagina(html: str, url_pagina: str, start_atual: int) -> str | None:
    """URL da próxima página do arquivo anual, ou None.

    Funciona tanto se ?start= for índice de página quanto deslocamento de itens:
    escolhe o menor start visível maior que o atual.
    """
    sopa = BeautifulSoup(html, "lxml")
    caminho_base = urlparse(url_pagina).path
    candidatos = []
    for a in sopa.find_all("a", href=True):
        href = urljoin(url_pagina, a["href"])
        u = urlparse(href)
        if u.path != caminho_base:
            continue
        q = parse_qs(u.query)
        if "start" in q:
            try:
                s = int(q["start"][0])
            except ValueError:
                continue
            if s > start_atual:
                candidatos.append(s)
    if not candidatos:
        return None
    base = urlparse(url_pagina)
    return f"{base.scheme}://{base.netloc}{caminho_base}?start={min(candidatos)}"


def parse_artigo(html: str, url: str) -> dict:
    sopa = BeautifulSoup(html, "lxml")
    for lixo in sopa(["script", "style", "noscript"]):
        lixo.decompose()

    cont = (sopa.select_one("div.item-page") or sopa.select_one("article")
            or sopa.select_one("main") or sopa.body or sopa)

    titulo = ""
    for sel in ("[itemprop=headline]", "h1", "h2"):
        el = cont.select_one(sel)
        if el and _limpo(el.get_text()):
            titulo = _limpo(el.get_text())
            break
    if not titulo and sopa.title:
        titulo = re.sub(r"^MPDFT\s*-\s*", "", _limpo(sopa.title.get_text()))

    texto_cont = cont.get_text("\n")
    mp = PUBLICADO_RE.search(texto_cont)
    data_pub = _data_iso(mp.group(1)) if mp else ""
    hora_pub = (mp.group(2) or "") if mp else ""

    tags = []
    for a in cont.select("a[href*='/tags/']"):
        t = _limpo(a.get_text())
        if t and t not in tags:
            tags.append(t)

    corpo_el = cont.select_one("[itemprop=articleBody]")
    if corpo_el is None:
        corpo_el = cont
    subtitulo = ""
    for em in corpo_el.find_all(["em", "i"]):
        t = _limpo(em.get_text())
        if len(t) > 25:
            subtitulo = t
            break
    if not subtitulo:  # às vezes o subtítulo fica fora do articleBody
        for em in cont.find_all(["em", "i"]):
            t = _limpo(em.get_text())
            if len(t) > 25:
                subtitulo = t
                break

    paragrafos = [_limpo(p.get_text(" ")) for p in corpo_el.find_all(["p", "li"])]
    corpo = "\n".join(p for p in paragrafos if p) or _limpo(corpo_el.get_text(" "))
    # corta o bloco de contato da assessoria, quando houver
    corpo = re.split(r"\n?Secretaria de Comunica[çc][ãa]o", corpo)[0].strip()

    links_pdf = [urljoin(url, a["href"]) for a in corpo_el.find_all("a", href=True)
                 if a["href"].lower().split("?")[0].endswith(".pdf")]

    m = ARTIGO_RE.search(urlparse(url).path)
    registro = {
        "id": int(m.group(1)) if m else None,
        "url": url,
        "titulo": titulo,
        "subtitulo": subtitulo,
        "data_publicacao": data_pub,
        "hora_publicacao": hora_pub,
        "tags": " | ".join(tags),
        "links_pdf": " | ".join(dict.fromkeys(links_pdf)),
        "n_caracteres": len(corpo),
    }
    registro.update(analisar_texto(titulo, subtitulo, corpo))
    registro["texto"] = corpo
    return registro


def listar_ano(cliente, ano: int, max_paginas: int | None = None) -> list[dict]:
    for url in urls_candidatas(ano):
        try:
            status, html = cliente.get(url)
        except RuntimeError as e:
            log.warning("Ano %s: falha em %s: %s", ano, url, e)
            continue
        if status == 200 and parse_listagem(html, url):
            itens = _percorrer(cliente, ano, url, max_paginas)
            if itens:
                return itens
        log.info("Ano %s: nada em %s (HTTP %s), tentando a próxima forma de URL", ano, url, status)
    log.warning("Ano %s: nenhuma página de arquivo encontrada", ano)
    return []


def _percorrer(cliente, ano: int, url: str, max_paginas: int | None) -> list[dict]:
    start = 0
    vistos: dict[str, dict] = {}
    paginas = 0
    while url:
        try:
            status, html = cliente.get(url)
        except RuntimeError as e:
            log.error("Ano %s: falha de rede em %s: %s (listagem do ano ficou parcial)", ano, url, e)
            break
        if status != 200:
            log.warning("Arquivo %s: HTTP %s em %s", ano, status, url)
            break
        novos = 0
        for item in parse_listagem(html, url):
            # descarta links de outros anos (barra lateral de "últimas notícias", redirecionamentos)
            if item["data_lista"] and not item["data_lista"].startswith(str(ano)):
                continue
            if f"noticias-{ano}" not in item["url"] and "/noticias/noticias-" in item["url"]:
                continue
            if item["url"] not in vistos:
                item["ano_arquivo"] = ano
                vistos[item["url"]] = item
                novos += 1
        paginas += 1
        log.info("Ano %s, página %d (start=%d): %d novas notícias, %d no total",
                 ano, paginas, start, novos, len(vistos))
        if max_paginas and paginas >= max_paginas:
            break
        prox = proxima_pagina(html, url, start)
        if not prox or (novos == 0 and paginas > 1):
            break
        start = int(parse_qs(urlparse(prox).query)["start"][0])
        url = prox
    return list(vistos.values())


def coletar(cliente, anos: list[int], todas: bool = False, max_paginas: int | None = None,
            max_artigos: int | None = None, limite_minutos: float | None = None):
    """Devolve (lista_de_itens, artigos_baixados, falhas, situacao)."""
    import time
    fim = time.monotonic() + limite_minutos * 60 if limite_minutos else None
    situacao = "completo"
    lista: list[dict] = []
    for ano in anos:
        if fim and time.monotonic() > fim:
            situacao = "limite de tempo"
            break
        lista.extend(listar_ano(cliente, ano, max_paginas=max_paginas))
    for item in lista:
        item["passa_filtro_titulo"] = bool(FILTRO_TITULO.search(item["titulo"]))

    alvo = lista if todas else [i for i in lista if i["passa_filtro_titulo"]]
    if max_artigos:
        alvo = alvo[:max_artigos]
    log.info("%d notícias listadas; baixando %d artigos", len(lista), len(alvo))

    artigos, falhas = [], []
    for n, item in enumerate(alvo, 1):
        if fim and time.monotonic() > fim:
            situacao = "limite de tempo"
            break
        try:
            status, html = cliente.get(item["url"])
        except RuntimeError as e:
            log.error("Falhou %s: %s", item["url"], e)
            falhas.append({"url": item["url"], "erro": str(e)[:300]})
            continue
        if status != 200:
            log.warning("HTTP %s em %s", status, item["url"])
            falhas.append({"url": item["url"], "erro": f"HTTP {status}"})
            continue
        art = parse_artigo(html, item["url"])
        art["data_lista"] = item.get("data_lista", "")
        art["ano_arquivo"] = item.get("ano_arquivo")
        artigos.append(art)
        if n % 50 == 0:
            log.info("  %d/%d artigos", n, len(alvo))
    return lista, artigos, falhas, situacao
