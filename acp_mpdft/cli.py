"""Linha de comando: python -m acp_mpdft <comando> [opções]

Comandos
  noticias        coleta notícias do MPDFT e marca as que tratam de ACP
  datajud         baixa metadados das ACPs do TJDFT no DataJud (CNJ)
  jurisprudencia  baixa acórdãos da API de jurisprudência do TJDFT
  cruzar          liga os números de processo das notícias ao DataJud
  diagnostico     testa os parsers em uma página real e mostra o que extraiu
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

from . import datajud, jurisdf, noticias
from .http import Cliente

log = logging.getLogger("acp_mpdft")


def _anos(texto: str) -> list[int]:
    anos: list[int] = []
    for parte in texto.split(","):
        parte = parte.strip()
        if "-" in parte:
            a, b = (int(x) for x in parte.split("-"))
            anos.extend(range(a, b + 1))
        elif parte:
            anos.append(int(parte))
    return anos


def _conferencia(pasta: Path, etapa: str, dados: dict) -> None:
    """Grava um relatório de conferência por etapa (lido pelo resumo do workflow)."""
    import json
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / f"conferencia_{etapa}.json").write_text(json.dumps(dados, ensure_ascii=False, indent=1),
                                                     encoding="utf-8")


def _salvar(linhas: list[dict], caminho: Path) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(linhas)
    tmp = caminho.with_suffix(".tmp")
    df.to_csv(tmp, index=False, encoding="utf-8-sig")
    tmp.replace(caminho)  # gravação atômica
    log.info("Gravado %s (%d linhas)", caminho, len(df))


# ------------------------------------------------------------------ comandos
def cmd_noticias(args, cli: Cliente) -> None:
    lista, artigos, falhas, situacao = noticias.coletar(
        cli, _anos(args.anos), todas=args.todas, max_paginas=args.max_paginas,
        max_artigos=args.max_artigos, limite_minutos=args.limite_minutos)
    _salvar(lista, args.saida / "noticias_lista.csv")
    _salvar(artigos, args.saida / "noticias_artigos.csv")
    _salvar(falhas, args.saida / "noticias_falhas.csv")
    acp = [a for a in artigos if a["menciona_acp"]]
    _salvar(acp, args.saida / "noticias_acp.csv")
    conf = {"listadas": len(lista), "lidas": len(artigos), "falhas": len(falhas),
            "mencionam_acp": len(acp), "situacao": situacao,
            "completo": situacao == "completo" and not falhas}
    _conferencia(args.saida, "noticias", conf)
    print(f"Conferência notícias: {conf}")


def cmd_datajud(args, cli: Cliente) -> None:
    procs, movs, conf = datajud.buscar_por_classe(cli, args.classes, desde=args.desde, ate=args.ate,
                                                  maximo=args.maximo)
    _salvar(procs, args.saida / "datajud_acps_tjdft.csv")
    if not args.sem_movimentos:
        _salvar(movs, args.saida / "datajud_acps_tjdft_movimentos.csv")
    _conferencia(args.saida, "datajud", conf)
    print(f"{len(procs)} registros (processo × grau) no período. Conferência: {conf}")
    if conf["erro"]:
        sys.exit(1)


def cmd_jurisprudencia(args, cli: Cliente) -> None:
    filtros = []
    for f in args.filtro or []:
        campo, _, valor = f.partition("=")
        filtros.append((campo.strip(), valor.strip()))
    regs, total = jurisdf.pesquisar(cli, args.consulta, filtros, tamanho=args.tamanho,
                                    maximo=args.maximo)
    _salvar(regs, args.saida / args.arquivo)
    print(f"{len(regs)} de {total} acórdãos gravados.")


def cmd_cruzar(args, cli: Cliente) -> None:
    arq = args.saida / "noticias_artigos.csv"
    if not arq.exists():
        sys.exit(f"Não achei {arq}. Rode antes: python -m acp_mpdft noticias ...")
    art = pd.read_csv(arq, dtype=str).fillna("")
    if not args.todas_noticias:
        art = art[art["menciona_acp"].str.lower() == "true"]
    pares = []
    for _, r in art.iterrows():
        for n in filter(None, (x.strip() for x in r["numeros_cnj_tjdft"].split("|"))):
            pares.append({"numero_processo": n, "noticia_id": r["id"], "noticia_url": r["url"],
                          "noticia_titulo": r["titulo"], "noticia_data": r["data_publicacao"],
                          "siglas_orgao": r["siglas_orgao"], "promotorias": r["promotorias"],
                          "acp_e_ajuizamento": r["acp_e_ajuizamento"]})
    if not pares:
        print("Nenhum número CNJ do TJDFT nas notícias selecionadas.")
        return
    numeros = sorted({p["numero_processo"] for p in pares})
    procs, movs = datajud.buscar_por_numeros(cli, numeros)
    df_n = pd.DataFrame(pares)
    df_p = pd.DataFrame(procs) if procs else pd.DataFrame(columns=["numero_processo"])
    junto = df_n.merge(df_p, on="numero_processo", how="left")
    junto["classe_eh_acp"] = junto["classe_codigo"].isin(list(datajud.CLASSES)) if "classe_codigo" in junto else False
    _salvar(junto.to_dict("records"), args.saida / "acps_mpdft_cruzadas.csv")
    if movs:
        _salvar(movs, args.saida / "acps_mpdft_movimentos.csv")
    achados = junto["classe_codigo"].notna().sum() if "classe_codigo" in junto else 0
    print(f"{len(numeros)} números citados; {achados} linhas encontradas no DataJud.")


def cmd_diagnostico(args, cli: Cliente) -> None:
    itens, html, url = [], "", ""
    for url in noticias.urls_candidatas(args.ano):
        try:
            status, html = cli.get(url, cachear=False)
        except RuntimeError as e:
            print(f"Arquivo {args.ano}: falha em {url}: {e}")
            continue
        itens = noticias.parse_listagem(html, url) if status == 200 else []
        print(f"Arquivo {args.ano}: HTTP {status}, {len(html)} caracteres, {len(itens)} itens em {url}")
        if itens:
            break
    print(f"  {len(itens)} itens reconhecidos. Primeiros:")
    for i in itens[:5]:
        print(f"   - {i['data_lista']} | {i['titulo'][:80]} | {i['url']}")
    print(f"  próxima página: {noticias.proxima_pagina(html, url, 0)}")
    if itens:
        alvo = args.url or itens[0]["url"]
        status, html = cli.get(alvo, cachear=False)
        art = noticias.parse_artigo(html, alvo)
        print(f"\nArtigo: HTTP {status} {alvo}")
        for k in ("titulo", "subtitulo", "data_publicacao", "tags", "numeros_cnj", "siglas_orgao",
                  "promotorias", "menciona_acp", "n_caracteres"):
            print(f"  {k}: {str(art[k])[:150]}")
        print(f"  início do texto: {art['texto'][:300]!r}")
    if args.salvar_html:
        Path("diagnostico_arquivo.html").write_text(html, encoding="utf-8")
        print("HTML gravado em diagnostico_arquivo.html")


def cmd_universo(args, cli: Cliente) -> None:
    from . import universo
    a0, a1 = int(args.desde[:4]), int(args.ate[:4])
    fontes, falhas = {}, []
    fontes["datajud"] = universo.de_datajud(args.saida / "datajud_acps_tjdft.csv")
    fontes["noticias"] = universo.de_noticias(args.saida / "noticias_artigos.csv")
    if not args.sem_pje_ativos:
        fontes["pje_ativos"], f = universo.de_pje_ativos(cli, a0, a1)
        falhas += f
    if not args.sem_jurisdf:
        fontes["jurisdf"], f = universo.de_jurisdf(cli, args.consulta_jurisdf, args.maximo_jurisdf)
        falhas += f
    novas = universo.montar(fontes, a0, a1)
    # acumulado fica na pasta do cache, que o workflow guarda entre execuções
    acum = args.saida / "cache" / "universo_acumulado.csv"
    # sementes/: listas de execuções anteriores (e, no futuro, a lista oficial da LAI)
    for semente in sorted(Path("sementes").glob("*.csv")):
        sem = pd.read_csv(semente, dtype=str).fillna("")
        cols = [c for c in sem.columns if c.startswith("fonte_")]
        universo.acumular([{"numero_processo": r["numero_processo"],
                            **{c: r.get(c) == "True" for c in cols}} for r in sem.to_dict("records")], acum)
        log.info("Semente %s: %d números", semente.name, len(sem))
    linhas = universo.acumular(novas, acum)
    linhas = [r for r in linhas if args.desde[:4] <= r["numero_processo"][11:15] <= args.ate[:4]]
    _salvar(linhas, args.saida / "universo_numeros.csv")
    _salvar(falhas, args.saida / "universo_falhas.csv")
    por_fonte = {f: sum(1 for r in linhas if r[f"fonte_{f}"]) for f in universo.FONTES}
    conf = {"numeros_unicos": len(linhas), "novos_nesta_execucao": len(novas), "por_fonte": por_fonte,
            "falhas": len(falhas),
            "completo": not falhas,
            "aviso": "universo provisório: viés para ativos, recorridos e noticiados"}
    _conferencia(args.saida, "universo", conf)
    print(f"Universo provisório: {conf}")


def cmd_pje(args, cli: Cliente) -> None:
    from . import pje
    numeros: list[str] = []
    arq_dj = args.saida / "datajud_acps_tjdft.csv"
    if arq_dj.exists():
        dj = pd.read_csv(arq_dj, dtype=str).fillna("")
        if "grau" in dj:
            dj = dj[dj["grau"].isin(["G1", ""])]
        ano = dj["numero_processo"].str[11:15]   # ano da propositura (ver datajud.py)
        if args.desde:
            dj = dj[ano >= args.desde[:4]]
        if args.ate:
            dj = dj[ano <= args.ate[:4]]
        numeros += dj["numero_processo"].tolist()
        log.info("%d números do DataJud no período", len(numeros))
    arq_un = args.saida / "universo_numeros.csv"
    if arq_un.exists():
        un = pd.read_csv(arq_un, dtype=str).fillna("")
        ano = un["numero_processo"].str[11:15]
        if args.desde:
            un = un[ano >= args.desde[:4]]
        if args.ate:
            un = un[ano <= args.ate[:4]]
        numeros += un["numero_processo"].tolist()
        log.info("%d números no universo provisório", len(un))
    arq_not = args.saida / "noticias_artigos.csv"
    if arq_not.exists():
        nt = pd.read_csv(arq_not, dtype=str).fillna("")
        for v in nt.get("numeros_cnj_tjdft", []):
            numeros += [x.strip() for x in v.split("|") if x.strip()]
    for f in args.numeros or []:
        numeros += [x.strip() for x in Path(f).read_text().split() if x.strip()]
    numeros = list(dict.fromkeys(numeros))
    if not numeros:
        sys.exit("Nenhum número de processo. Rode antes 'datajud' (e/ou 'noticias') ou use --numeros ARQ.")
    log.info("Consultando %d processos no PJe", len(numeros))
    def gravar(procs, docs, textos, falhas):
        _salvar(procs, args.saida / "pje_processos.csv")
        _salvar(docs, args.saida / "pje_documentos.csv")
        _salvar(textos, args.saida / "pje_textos.csv")
        _salvar(falhas, args.saida / "pje_falhas.csv")

    procs, docs, textos, falhas, situacao = pje.coletar(
        cli, numeros, pasta_pdf=(args.saida / "pdfs") if args.volumes else None,
        so_mpdft=not args.todos, max_processos=args.maximo, limite_minutos=args.limite_minutos,
        checkpoint=gravar)
    gravar(procs, docs, textos, falhas)
    n_mp = sum(1 for p in procs if p.get("autor_mpdft"))
    alvo = min(len(numeros), args.maximo or len(numeros))
    conf = {"numeros_a_consultar": alvo, "consultados_ok": len(procs), "falhas": len(falhas),
            "nao_encontrados_no_pje": sum(1 for p in procs if p.get("encontrado_pje") is False),
            "com_mpdft_no_polo_ativo": n_mp, "textos": len(textos),
            "textos_vazios": sum(1 for t in textos if not t["texto"]),
            "processos_parciais": sum(1 for p in procs if p.get("consultas_faltantes")),
            "situacao": situacao,
            "completo": situacao == "completo" and not falhas and len(procs) == alvo}
    _conferencia(args.saida, "pje", conf)
    print(f"Conferência PJe: {conf}")
    if not conf["completo"]:
        print("COLETA INCOMPLETA: rode o workflow de novo com as mesmas datas. O que já foi baixado "
              "fica guardado; ele só tenta o que falta e as falhas.")


def cmd_sonda(args, cli: Cliente) -> None:
    from . import sonda
    cli.tentativas = 2
    print(sonda.rodar(cli, args.saida / "sonda"))


# ------------------------------------------------------------------- parser
def montar_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="acp_mpdft", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--saida", type=Path, default=Path("dados"), help="pasta de saída (padrão: dados)")
    p.add_argument("--pausa", type=float, default=1.0, help="segundos entre requisições (padrão: 1)")
    p.add_argument("--sem-cache", action="store_true", help="ignora o cache em dados/cache")
    p.add_argument("-v", "--verboso", action="store_true")
    sub = p.add_subparsers(dest="comando", required=True)

    s = sub.add_parser("noticias", help="coleta notícias do MPDFT")
    s.add_argument("--anos", default="2017-2024", help="ex.: 2017-2024 ou 2018,2020")
    s.add_argument("--todas", action="store_true",
                   help="baixa todas as notícias, não só as que passam no pré-filtro de título")
    s.add_argument("--max-paginas", type=int, help="limite de páginas por ano (para testes)")
    s.add_argument("--max-artigos", type=int, help="limite de artigos baixados (para testes)")
    s.add_argument("--limite-minutos", type=float, help="para antes desse tempo e grava o que já coletou")
    s.set_defaults(func=cmd_noticias)

    s = sub.add_parser("datajud", help="ACPs do TJDFT no DataJud")
    s.add_argument("--classes", type=int, nargs="+", default=[65],
                   help="códigos TPU (65 = ACP cível; 64 = improbidade). Padrão: 65")
    s.add_argument("--desde", help="data mínima de ajuizamento, AAAA-MM-DD")
    s.add_argument("--ate", help="data máxima de ajuizamento, AAAA-MM-DD")
    s.add_argument("--maximo", type=int, help="limite de documentos lidos (para testes)")
    s.add_argument("--sem-movimentos", action="store_true", help="não grava a tabela de movimentos")
    s.set_defaults(func=cmd_datajud)

    s = sub.add_parser("jurisprudencia", help="acórdãos do TJDFT (JurisDF)")
    s.add_argument("--consulta", default='"ação civil pública" "Ministério Público"',
                   help="termos de busca (sintaxe do JurisDF)")
    s.add_argument("--filtro", action="append", metavar="CAMPO=VALOR",
                   help="ex.: --filtro dataPublicacao=2025-01-01 (pode repetir)")
    s.add_argument("--tamanho", type=int, default=40, help="registros por página")
    s.add_argument("--maximo", type=int, help="limite de registros")
    s.add_argument("--arquivo", default="jurisprudencia_tjdft.csv")
    s.set_defaults(func=cmd_jurisprudencia)

    s = sub.add_parser("cruzar", help="liga notícias ao DataJud pelo número do processo")
    s.add_argument("--todas-noticias", action="store_true",
                   help="usa números de todas as notícias, não só das que mencionam ACP")
    s.set_defaults(func=cmd_cruzar)

    s = sub.add_parser("universo", help="lista provisória de números (DataJud + PJe ativos + JurisDF + notícias)")
    s.add_argument("--desde", default="2017-01-01")
    s.add_argument("--ate", default="2024-12-31")
    s.add_argument("--sem-pje-ativos", action="store_true")
    s.add_argument("--sem-jurisdf", action="store_true")
    s.add_argument("--consulta-jurisdf", default='"ação civil pública" "ministério público do distrito federal"')
    s.add_argument("--maximo-jurisdf", type=int, help="limite de acórdãos lidos")
    s.set_defaults(func=cmd_universo)

    s = sub.add_parser("pje", help="partes, decisões e sentenças das ACPs na consulta pública do PJe")
    s.add_argument("--desde", help="filtra os números do DataJud por ajuizamento (AAAA-MM-DD)")
    s.add_argument("--ate", help="idem, data máxima")
    s.add_argument("--numeros", nargs="+", metavar="ARQ", help="arquivo(s) texto com números CNJ, um por linha")
    s.add_argument("--todos", action="store_true", help="detalha também ACPs que não são do MPDFT")
    s.add_argument("--volumes", action="store_true",
                   help="baixa o PDF do volume 1 dos processos físicos migrados (contém a inicial)")
    s.add_argument("--maximo", type=int, help="limite de processos (para testes)")
    s.add_argument("--limite-minutos", type=float, help="para antes desse tempo e grava o que já coletou")
    s.set_defaults(func=cmd_pje)

    s = sub.add_parser("sonda", help="verifica o que cada fonte responde (PJe, MPDFT, DataJud...)")
    s.set_defaults(func=cmd_sonda)

    s = sub.add_parser("diagnostico", help="testa os parsers numa página real")
    s.add_argument("--ano", type=int, default=2025)
    s.add_argument("--url", help="URL de uma notícia específica")
    s.add_argument("--salvar-html", action="store_true")
    s.set_defaults(func=cmd_diagnostico)
    return p


def main(argv: list[str] | None = None) -> None:
    args = montar_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verboso else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    cli = Cliente(cache_dir=args.saida / "cache", pausa=args.pausa, usar_cache=not args.sem_cache)
    args.func(args, cli)


if __name__ == "__main__":
    main()
