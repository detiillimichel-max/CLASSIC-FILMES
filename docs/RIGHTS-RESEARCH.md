# Motor de Pesquisa de Direitos — CLASSIC-FILMES

## Objetivo

Pesquisar candidatos de identificação e metadados para os registros importados, em paralelo e com cache persistente entre execuções. O motor não concede direitos, não altera o estado jurídico do catálogo e nunca habilita reprodução.

## Fontes iniciais

- Internet Archive Advanced Search: identifica itens e metadados declarados pelo depositante, inclusive campos de direitos/licença quando disponíveis.
- Library of Congress loc.gov JSON API: pesquisa registros de filmes e vídeos e metadados curatoriais.
- Wikidata Entity Search: auxilia a identificar obras, pessoas e entidades relacionadas; não é fonte de prova de direitos.

As APIs públicas possuem limites de uso. O motor aplica intervalos mínimos por provedor, timeout e limite de trabalhadores. Aumentar a concorrência não significa poder ignorar as políticas das fontes.

## Como executar

GitHub → Actions → Pesquisar evidências de direitos → Run workflow.

- limit=100: piloto inicial.
- limit=0: tenta processar todo o catálogo em uma execução.
- workers=8: concorrência total inicial (permitido de 1 a 16).

O workflow publica um artefato baixável com evidências, manifesto e cache. Os resultados não são gravados automaticamente na branch principal, evitando commits enormes e permitindo auditar o piloto antes de escalar.

## Arquivos de saída

- rights/evidence.jsonl: candidatos encontrados por título, com provedor, título correspondente, link do registro, declaração de direitos quando fornecida, erros e data da consulta.
- rights/research-manifest.json: contagens, parâmetros e política aplicada.
- rights/cache/search-cache.jsonl: cache para evitar repetir consultas idênticas em execuções futuras.

## Interpretação obrigatória

- CANDIDATES_FOUND: foram encontrados registros candidatos; não significa aprovação.
- NO_MATCH_FOUND: nenhuma correspondência foi encontrada nas fontes consultadas.
- SOURCE_ERROR: uma ou mais fontes falharam; não interpretar como ausência de direitos.
- NEEDS_IDENTIFICATION: o registro não tem título utilizável.

Toda correspondência precisa ser conferida quanto à identidade da obra, versão, país, autoria, ano e cadeia de direitos. Uma declaração inserida por usuário em um repositório, a presença no Internet Archive, a idade presumida ou uma correspondência de título não constituem prova jurídica suficiente.

O resultado mantém rights_decision=HUMAN_REVIEW_REQUIRED e playback_enabled=false. O motor nunca altera os 50.140 registros originais.

## Limitações da primeira versão

A pesquisa inicial usa correspondência lexical de títulos e três catálogos gerais. Não é uma decisão jurídica, não verifica automaticamente todos os registros oficiais de copyright de todos os países e pode produzir falsos positivos/negativos. A etapa seguinte deve adicionar enriquecimento por identificadores, aliases, datas, autores, país e fontes oficiais específicas por jurisdição.
