# Motor de Pesquisa de Direitos — CLASSIC-FILMES

## Objetivo

Pesquisar candidatos de identificação e metadados para os registros importados. O motor não concede direitos, não altera o estado jurídico do catálogo e nunca habilita reprodução.

## Fontes iniciais

- Internet Archive Advanced Search: identifica itens e metadados declarados pelo depositante, inclusive campos de direitos/licença quando disponíveis.
- Library of Congress loc.gov JSON API: pesquisa registros de filmes e vídeos e metadados curatoriais.
- Wikidata Entity Search: auxilia a identificar obras, pessoas e entidades relacionadas; não é fonte de prova de direitos.

## Proteção contra falhas das APIs

A versão 1.1 aplica:
- Uma única requisição ativa por provedor, com trava independente por serviço.
- Intervalos mínimos conservadores: Internet Archive 1,0 s; Library of Congress 1,5 s; Wikidata 2,0 s.
- Timeouts ampliados: 35 s para Internet Archive e 45 s para as outras fontes.
- Até quatro tentativas por chamada (uma inicial e três retentativas).
- Retentativas para HTTP 429 e erros transitórios 5xx, respeitando Retry-After quando fornecido e usando espera exponencial com variação aleatória.
- Falhas transitórias não são gravadas no cache. Apenas respostas bem-sucedidas são reaproveitadas.
- Cache persistido pelo GitHub Actions entre execuções, para não repetir pesquisas concluídas.
- Diagnóstico por provedor em cada registro: estado, quantidade de resultados, duração, uso de cache e mensagem de erro.
- Concorrência padrão reduzida para quatro registros simultâneos; o limite permitido é de oito.

O objetivo é reduzir bloqueios e timeouts sem pressionar as APIs públicas. Retentativas não garantem que um provedor esteja disponível; falhas remanescentes continuam identificadas como falhas, nunca como ausência de direitos.

## Como executar

GitHub → Actions → Pesquisar evidências de direitos → Run workflow.

- limit=100: piloto.
- limit=0: tenta processar todo o catálogo em uma execução, somente após validação dos pilotos.
- workers=4: padrão conservador (permitido de 1 a 8).

O workflow publica um artefato baixável com evidências, manifesto e cache. Os resultados não são gravados automaticamente na branch principal, evitando commits enormes e permitindo auditar cada execução antes de escalar.

## Arquivos de saída

- rights/evidence.jsonl: candidatos encontrados por título, com provedor, título correspondente, link do registro, declaração de direitos quando fornecida, erros e diagnóstico por provedor.
- rights/research-manifest.json: contagens gerais, contagens de falhas por provedor, parâmetros e política aplicada.
- rights/cache/search-cache.jsonl: cache somente de consultas bem-sucedidas, reaproveitado entre execuções.

## Interpretação obrigatória

- CANDIDATES_FOUND: foram encontrados registros candidatos; não significa aprovação.
- NO_MATCH_FOUND: nenhuma correspondência foi encontrada nas fontes consultadas e nenhuma falha impediu a pesquisa.
- SOURCE_ERROR: nenhuma correspondência foi encontrada porque uma ou mais fontes falharam; não interpretar como ausência de direitos.
- NEEDS_IDENTIFICATION: o registro não tem título utilizável.

Toda correspondência precisa ser conferida quanto à identidade da obra, versão, país, autoria, ano e cadeia de direitos. Uma declaração inserida por usuário em um repositório, a presença no Internet Archive, a idade presumida ou uma correspondência de título não constituem prova jurídica suficiente.

O resultado mantém rights_decision=HUMAN_REVIEW_REQUIRED e playback_enabled=false. O motor nunca altera os 50.140 registros originais.

## Limitações

A pesquisa usa correspondência lexical de títulos e três catálogos gerais. Não é uma decisão jurídica, não verifica automaticamente todos os registros oficiais de copyright de todos os países e pode produzir falsos positivos/negativos. A etapa seguinte deve adicionar enriquecimento por identificadores, aliases, datas, autores, país e fontes oficiais específicas por jurisdição.
