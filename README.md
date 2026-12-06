# acp-mpdft

Coleta de dados sobre ações civis públicas (ACPs) do Ministério Público do Distrito Federal e
Territórios, para pesquisa sobre a atuação do MP no DF.

## Aviso sobre o universo de processos (dez/2026)

O índice público do TJDFT no DataJud está **incompleto** (254 ACPs/improbidade em todos os anos)
e a consulta pública do PJe **não lista processos arquivados** na busca por nome ou CNPJ. Por isso
o comando `universo` monta uma lista **provisória**, juntando DataJud + PJe (ativos) + acórdãos do
JurisDF + números citados nas notícias, e marca a fonte de cada número (colunas `fonte_*`). Essa lista
tem viés para processos ativos, recorridos e noticiados. A lista completa deve ser pedida ao TJDFT
via LAI; quando chegar, basta salvá-la em `dados/universo_numeros.csv` (coluna `numero_processo`).

## Por que três fontes

Nenhuma fonte pública dá, sozinha, "todas as ACPs ajuizadas pelo MPDFT". Por isso o scraper combina três fontes:

| Fonte | O que dá | Limite |
|---|---|---|
| **Notícias do MPDFT** (Sala de Imprensa) | ACPs que o próprio MP divulga: promotoria, tema, réu, pedidos, valores, nº do processo, nº do inquérito civil | Só o que foi noticiado (viés de seleção institucional) |
| **DataJud / CNJ** (API pública) | Universo das ACPs (classe 65) no TJDFT: vara, data, assuntos, movimentos | **Não traz partes**: não distingue MPDFT de DPDF, associações etc. |
| **JurisDF / TJDFT** (API de jurisprudência) | Acórdãos (ementa, turma, relator, resultado) | Só o que chega ao 2º grau; partes não vêm estruturadas |

**Fonte principal: consulta pública do PJe do TJDFT** (comando `pje`). A partir dos números de
ACP do DataJud, consulta cada processo na API da consulta pública e:
- identifica se o MPDFT está no polo ativo (resolve a falta de partes no DataJud);
- grava partes, vara, assunto, data de distribuição e situação (`pje_processos.csv`);
- lista os documentos públicos (`pje_documentos.csv`);
- baixa o texto das primeiras decisões e das sentenças (`pje_textos.csv`). A primeira decisão
  costuma resumir fatos, pedidos e a promotoria autora; a petição inicial do MP não é pública
  nos processos nativos do PJe;
- com `--volumes`, baixa o PDF do volume 1 dos processos físicos migrados, que contém a
  inicial (imagem escaneada, precisa de OCR).

A busca por nome de parte no PJe só devolve processos ativos, por isso o universo vem do DataJud
e a consulta ao PJe é feita número a número (funciona também para arquivados).

O comando `cruzar` liga as duas primeiras: pega os números CNJ citados nas notícias e busca os
metadados judiciais no DataJud. O resultado é um conjunto de ACPs **confirmadamente do MPDFT**,
enriquecido com os dados do tribunal.

## Rodar sem instalar nada (GitHub Actions)

1. No GitHub, abra a aba **Actions** do repositório.
2. Na lista à esquerda, clique em **Coleta ACPs MPDFT** e depois em **Run workflow**.
3. Ajuste os anos e as datas (o padrão é 2017–2024: ações nativas do PJe, com texto das decisões). Na primeira vez, marque **teste** para uma
   rodada curta. Clique em **Run workflow**.
4. Quando a execução terminar, abra-a. O resumo mostra quantos registros vieram e o resultado do
   diagnóstico. Em **Artifacts**, baixe `dados-acp-mpdft`: é um zip com os CSVs.

A coleta completa de 2017–2024 leva várias horas e pode precisar de mais de uma execução, porque há uma pausa de 1 s entre
requisições. Se cair no meio, rode de novo: o cache faz ela retomar de onde parou.

## Instalação local (opcional)

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Uso

```bash
# 0. Teste rápido: confere se os parsers ainda batem com o site
python -m acp_mpdft diagnostico --ano 2025

# 1. Notícias (pré-filtra títulos; --todas baixa tudo e classifica pelo texto)
python -m acp_mpdft noticias --anos 2017-2024
python -m acp_mpdft noticias --anos 2024 --todas          # mais completo, mais lento

# 2. Universo de ACPs no TJDFT (65 = ACP cível; 64 = improbidade)
python -m acp_mpdft datajud --classes 65 64 --desde 2017-01-01 --ate 2024-12-31

# 3. Acórdãos
python -m acp_mpdft jurisprudencia --consulta '"ação civil pública" "Ministério Público"'
python -m acp_mpdft jurisprudencia --filtro descricaoOrgaoJulgador="5ª Turma Cível"

# 4. Cruzamento notícias × DataJud
python -m acp_mpdft cruzar
```

Opções gerais (antes do comando): `--saida PASTA`, `--pausa SEGUNDOS` (padrão 1 s),
`--sem-cache`, `-v`.

Toda resposta é guardada em `dados/cache/`. Se a coleta parar, rode de novo e ela retoma sem
baixar o que já tem. Para testes, use `--max-paginas` e `--max-artigos`.

## Arquivos gerados (em `dados/`)

- `noticias_lista.csv`: todas as notícias listadas (data, título, URL, se passou no pré-filtro)
- `noticias_artigos.csv`: notícias lidas, com texto integral e os campos extraídos
- `noticias_acp.csv`: só as que mencionam ACP
- `datajud_acps_tjdft.csv` e `datajud_acps_tjdft_movimentos.csv`
- `jurisprudencia_tjdft.csv`
- `acps_mpdft_cruzadas.csv` e `acps_mpdft_movimentos.csv`

### Campos extraídos das notícias

São heurísticos, servem para triagem e não substituem a leitura:
`menciona_acp`, `acp_e_ajuizamento` (verbo de ajuizamento na mesma frase da ACP),
`menciona_improbidade`, `menciona_liminar`, `menciona_sentenca`, `menciona_acordo_tac`,
`menciona_dano_moral_coletivo`, `valores`, `numeros_cnj`, `numeros_cnj_tjdft`,
`procedimentos_mp` (inquéritos civis), `promotorias`, `siglas_orgao`, `reus_heuristica`,
`trechos_acp` (frases que mencionam ACP, para codificação manual), `tags`, `texto`.

## Notas metodológicas

- Uma notícia pode tratar de uma ACP já em curso (liminar, sentença, acordo). Use
  `acp_e_ajuizamento` e `data_ajuizamento` (do DataJud) para separar ajuizamento de desfecho.
- No DataJud, o mesmo processo aparece uma vez por grau (G1, G2). Deduplique por
  `numero_processo` quando for contar ações.
- Para a chave do DataJud, use a variável `DATAJUD_API_KEY`. Se não for definida, usa a chave
  pública que o CNJ divulgava em 2026; a vigente fica em
  https://datajud-wiki.cnj.jus.br/api-publica/acesso.
- O scraper identifica-se no User-Agent. Defina `ACP_CONTATO` com seu e-mail institucional.
- Termos de uso: o DataJud limita o volume de requisições; mantenha a pausa padrão.

## Testes

```bash
pip install pytest && python -m pytest -q
```
