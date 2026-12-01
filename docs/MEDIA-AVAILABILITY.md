# Disponibilidade de mídia — CLASSIC-FILMES

## Objetivo

Identificar, por lote, quais itens do catálogo têm arquivos de mídia públicos listados nos metadados do Internet Archive. Esta auditoria é técnica e separada da pesquisa de direitos.

## Segurança e direitos

- Não baixa nem reproduz arquivos de mídia.
- Não grava URLs diretas de reprodução.
- Não altera os 50.140 registros originais.
- Não muda `rights_status`, `playback_enabled` ou `playback_url`.
- Um arquivo listado no Internet Archive não prova que a obra está em domínio público nem que o aplicativo tem autorização para reproduzi-la.
- Os campos declarados de licença/direitos são sinais para revisão, não aprovação automática.

## Execução

GitHub → Actions → Auditar disponibilidade de mídia → Run workflow.

Entradas:
- `offset`: posição inicial do catálogo, começando em zero.
- `limit`: quantidade por lote (padrão 100).
- `workers`: registros processados em paralelo (1 a 8; padrão 4).

Exemplos de lotes sequenciais: offset 0, 100, 200, 300 etc. A consulta ao Internet Archive é serializada globalmente no processo para evitar rajadas ao mesmo host. O cache de metadados bem-sucedidos é restaurado entre execuções.

## Saídas

- `availability/evidence.jsonl`: um diagnóstico por registro.
- `availability/manifest.json`: contagens, lote e política aplicada.
- `availability/cache/metadata-cache.jsonl`: respostas de metadados bem-sucedidas, para reduzir consultas repetidas.

Estados técnicos:
- `MEDIA_FILES_FOUND`: metadados listam arquivos de mídia públicos.
- `NO_PUBLIC_MEDIA_FILE_FOUND`: nenhum arquivo público de mídia foi identificado.
- `NO_IDENTIFIER`: registro sem identificador de origem.
- `SOURCE_ERROR`: não foi possível consultar a fonte.

## Próxima etapa: revisão de direitos e liberação

Cruzar os resultados técnicos com a pesquisa de direitos. Somente após confirmar a identidade da obra, versão, território, titularidade e uma base válida de domínio público, licença ou autorização, o item poderá receber um registro explícito de liberação. A futura camada de publicação deve usar uma lista de permissões auditável e nunca inferir autorização a partir de HTTP 200, extensão de arquivo, idade aparente, presença no Internet Archive ou resultado de busca.

## Limitações

A primeira versão consulta o endpoint de metadados do Internet Archive por identificador. Ela não testa reprodução no navegador, codecs, CORS, DRM, estabilidade do arquivo nem todas as restrições de acesso. A presença do arquivo nos metadados é apenas um indício de disponibilidade.
