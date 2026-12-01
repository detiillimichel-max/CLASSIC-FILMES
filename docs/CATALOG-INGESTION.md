# Importação e política do catálogo — CLASSIC-FILMES

## Objetivo

Importar os registros da playlist Archive Watch como metadados de catálogo. Esta rotina não baixa, hospeda, incorpora nem reproduz os vídeos.

## Arquivos gerados

- `catalog/archivewatch/catalog.jsonl`: um objeto JSON por linha, um para cada entrada M3U.
- `catalog/archivewatch/manifest.json`: resumo da coleta, hash SHA-256 da fonte, contagens e política aplicada.

## Política padrão de direitos

Todo registro entra com:

- `rights_status: RIGHTS_PENDING`
- `rights_evidence_url: null`
- `rights_checked_at: null`
- `playback_enabled: false`
- `playback_url: null`

A reprodução só poderá ser habilitada individualmente após revisão e evidência verificável:

- `PUBLIC_DOMAIN_VERIFIED`: domínio público confirmado para a obra e a versão específica.
- `LICENSE_VERIFIED`: licença/autorização compatível com a forma de disponibilização confirmada.

Estados adicionais de revisão podem ser `RESTRICTED` e `SOURCE_UNAVAILABLE`. Esses estados nunca liberam reprodução.

## Proveniência e deduplicação

Cada item mantém fonte, identificador original quando disponível, nome/grupo, duração, poster (quando fornecido), data da coleta e hash SHA-256 dos metadados EXTINF. A chave `catalog_id` é determinística e preserva ocorrências repetidas da fonte, em vez de apagar possíveis edições diferentes.

A importação é reproduzível: uma nova coleta substitui o snapshot do catálogo na branch `main`, sem acumular cópias de execuções anteriores. O manifesto registra o hash da fonte para comparação entre coletas.

## Segurança

As URLs de reprodução presentes na M3U são descartadas pelo importador e não são gravadas no catálogo. O campo `playback_url` permanece explicitamente nulo para impedir que a interface trate uma URL da playlist como autorização.

O campo `poster_url` é apenas metadado de imagem externo; sua presença não prova direitos sobre a obra nem sobre a imagem.

## Execução

O workflow **Importar catálogo de metadados Archive Watch** pode ser iniciado manualmente em GitHub Actions ou é acionado quando o importador/workflow muda na `main`. A publicação ocorre somente depois de validar que todos os registros estão pendentes e com reprodução desabilitada.

## Limite da implementação atual

O repositório ainda não contém uma interface de aplicativo nem uma integração de banco de dados. Esta etapa entrega o snapshot versionado e a rotina automatizada; conectar a tela de catálogo e o fluxo de revisão individual exige primeiro uma estrutura de aplicação/backend no repositório.
