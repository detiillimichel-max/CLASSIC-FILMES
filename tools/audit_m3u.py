#!/usr/bin/env python3
"""Read-only auditor for the public Archive Watch M3U feed.

Downloads playlist text only. It never downloads or plays video files and never
stores playback URLs in the generated report.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

SOURCE_URL = "https://archivewatch.org/feeds/archivewatch.m3u"
MAX_BYTES = 50 * 1024 * 1024
USER_AGENT = "OIO-CLASSIC-FILMES-M3U-Auditor/1.0 (+https://github.com/detiillimichel-max/CLASSIC-FILMES)"
ATTRIBUTE_RE = re.compile(r'([A-Za-z0-9_-]+)="([^"]*)"')
EPISODE_RE = re.compile(r"\bS\d{1,2}\s*E\d{1,2}\b|\bSeason\s+\d+\b|\bEpisode\s+\d+\b", re.I)


def fetch_playlist(url: str) -> tuple[bytes, str, str]:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "audio/x-mpegurl, application/vnd.apple.mpegurl, text/plain, */*",
        },
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        status = getattr(response, "status", 200)
        if status != 200:
            raise RuntimeError(f"HTTP status inesperado: {status}")
        content_type = response.headers.get("Content-Type", "não informado")
        final_url = response.geturl()
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise RuntimeError("Playlist excede o limite de segurança de 50 MiB.")
    if not data.strip():
        raise RuntimeError("O servidor retornou uma playlist vazia.")
    return data, content_type, final_url


def parse_playlist(raw: bytes) -> tuple[list[dict], dict]:
    text = raw.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    records: list[dict] = []
    pending: dict | None = None
    extinf_count = 0
    malformed_extinf = 0
    non_comment_lines = 0

    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            extinf_count += 1
            if pending is not None:
                malformed_extinf += 1
            header, separator, title = line.partition(",")
            duration_match = re.match(r"#EXTINF:([^ ]+)", header)
            duration = duration_match.group(1) if duration_match else ""
            attrs = dict(ATTRIBUTE_RE.findall(header))
            pending = {
                "title": title.strip() if separator else "",
                "duration": duration,
                "attrs": attrs,
                "line": line_number,
                "url": None,
            }
            continue
        if line.startswith("#"):
            continue

        non_comment_lines += 1
        if pending is not None:
            pending["url"] = line
            records.append(pending)
            pending = None

    if pending is not None:
        malformed_extinf += 1

    return records, {
        "line_count": len(lines),
        "extinf_count": extinf_count,
        "non_comment_lines": non_comment_lines,
        "malformed_extinf": malformed_extinf,
        "header_present": any(line.strip().upper() == "#EXTM3U" for line in lines),
    }


def classify(record: dict) -> str:
    attrs = record["attrs"]
    group = attrs.get("group-title", "").casefold().strip()
    title = record["title"].casefold()
    combined = f"{group} {title}"

    if any(word in group for word in ("live channels", "live channel", "tv channels", "tv channel", "canais ao vivo")):
        return "live_channel"
    if EPISODE_RE.search(record["title"]) or any(
        word in group for word in ("series", "serial", "episod", "season", "série", "serie")
    ):
        return "series"
    if any(word in group for word in ("documentar", "documentary", "newsreel", "newsreels")):
        return "documentary"
    if any(word in group for word in ("cartoon", "animated film", "animation", "animação", "animacao")):
        return "cartoon"
    if any(
        word in group
        for word in ("movie", "movies", "film", "films", "feature", "cinema", "filme", "filmes",
                     "short", "ephemeral", "silent")
    ):
        return "movie"
    if "channel" in group or "canais" in group:
        return "live_channel"
    return "unclassified"

def safe_host(url: str | None) -> str:
    if not url:
        return "ausente"
    parsed = urlparse(url)
    return parsed.hostname or "URL não reconhecida"


def analyze(records: list[dict]) -> dict:
    types = Counter(classify(record) for record in records)
    groups = Counter(
        record["attrs"].get("group-title", "").strip() or "(sem group-title)"
        for record in records
    )
    schemes = Counter(
        urlparse(record["url"]).scheme or "(sem esquema)"
        for record in records if record["url"]
    )
    hosts = Counter(safe_host(record["url"]) for record in records if record["url"])

    title_keys = [
        re.sub(r"\s+", " ", record["title"].casefold()).strip()
        for record in records if record["title"].strip()
    ]
    url_keys = [record["url"].strip() for record in records]
    title_duplicates = sum(n - 1 for n in Counter(title_keys).values() if n > 1 and title_keys)
    url_duplicates = sum(n - 1 for n in Counter(url_keys).values() if n > 1)

    samples = []
    for record in records[:20]:
        attrs = record["attrs"]
        samples.append({
            "title": record["title"] or attrs.get("tvg-name") or "(sem título)",
            "type": classify(record),
            "group": attrs.get("group-title", ""),
            "tvg_id_present": bool(attrs.get("tvg-id")),
            "tvg_name_present": bool(attrs.get("tvg-name")),
            "duration": record["duration"],
            "url_host": safe_host(record["url"]),
        })

    return {
        "total_entries": len(records),
        "types": dict(types),
        "group_titles": groups.most_common(30),
        "url_schemes": dict(schemes),
        "url_hosts": hosts.most_common(20),
        "duplicate_titles_excess": title_duplicates,
        "duplicate_urls_excess": url_duplicates,
        "samples": samples,
        "attribute_presence": {
            name: sum(1 for record in records if name in record["attrs"])
            for name in ("tvg-id", "tvg-name", "tvg-logo", "group-title", "tvg-country", "tvg-language")
        },
    }


def render_report(data: bytes, content_type: str, final_url: str, parse_info: dict, stats: dict) -> str:
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    digest = hashlib.sha256(data).hexdigest()
    lines = [
        "# Auditoria técnica da playlist M3U — Archive Watch",
        "",
        f"- **Data da coleta:** {fetched_at}",
        f"- **Fonte solicitada:** {SOURCE_URL}",
        f"- **URL final:** {final_url}",
        f"- **Content-Type recebido:** {content_type}",
        f"- **Tamanho recebido:** {len(data):,} bytes",
        f"- **SHA-256 da resposta:** {digest}",
        "- **Escopo:** leitura de metadados da playlist; nenhum vídeo foi baixado ou reproduzido.",
        "- **Privacidade:** URLs completas de reprodução não são gravadas neste relatório.",
        "",
        "## Resultado geral",
        "",
        f"- **Entradas M3U pareadas:** {stats['total_entries']}",
        f"- **Linhas totais:** {parse_info['line_count']}",
        f"- **Cabeçalho #EXTM3U presente:** {'sim' if parse_info['header_present'] else 'não'}",
        f"- **Linhas #EXTINF:** {parse_info['extinf_count']}",
        f"- **Linhas não comentadas (possíveis URLs):** {parse_info['non_comment_lines']}",
        f"- **Cabeçalhos EXTINF sem URL correspondente:** {parse_info['malformed_extinf']}",
        "",
        "> A classificação é heurística e depende dos nomes de grupo/título encontrados. 'Não classificado' requer enriquecimento e revisão.",
        "",
        "## Classificação observada",
        "",
        "| Tipo inferido | Quantidade |",
        "|---|---:|",
    ]
    for kind, count in sorted(stats["types"].items()):
        lines.append(f"| {kind} | {count} |")
    lines += ["", "## Campos presentes", "", "| Campo M3U | Entradas com o campo |", "|---|---:|"]
    for name, count in stats["attribute_presence"].items():
        lines.append(f"| {name} | {count} |")
    lines += ["", "## Grupos mais frequentes", "", "| group-title | Quantidade |", "|---|---:|"]
    for group, count in stats["group_titles"]:
        lines.append(f"| {group.replace('|', chr(92) + '|')} | {count} |")
    lines += ["", "## Esquemas das referências", "", "| Esquema | Quantidade |", "|---|---:|"]
    for scheme, count in sorted(stats["url_schemes"].items()):
        lines.append(f"| {scheme} | {count} |")
    lines += ["", "## Hosts encontrados (sem caminhos ou tokens)", "", "| Host | Quantidade |", "|---|---:|"]
    for host, count in stats["url_hosts"]:
        lines.append(f"| {host} | {count} |")
    lines += [
        "",
        "## Duplicações indicativas",
        "",
        f"- Títulos repetidos além da primeira ocorrência: {stats['duplicate_titles_excess']}",
        f"- URLs repetidas além da primeira ocorrência: {stats['duplicate_urls_excess']}",
        "",
        "## Amostra das primeiras 20 entradas",
        "",
        "| # | Título | Tipo inferido | Grupo | tvg-id | tvg-name | Duração | Host da URL |",
        "|---:|---|---|---|---|---|---|---|",
    ]
    for index, item in enumerate(stats["samples"], start=1):
        title = item["title"].replace("|", chr(92) + "|")
        group = item["group"].replace("|", chr(92) + "|")
        lines.append(
            f"| {index} | {title} | {item['type']} | {group} | "
            f"{'sim' if item['tvg_id_present'] else 'não'} | "
            f"{'sim' if item['tvg_name_present'] else 'não'} | "
            f"{item['duration']} | {item['url_host']} |"
        )
    lines += [
        "",
        "## Limitações desta auditoria",
        "",
        "- O M3U não garante, por si só, sinopse, ano, elenco, pôster ou estrutura de temporadas.",
        "- group-title e padrões de título são pistas, não prova definitiva do tipo de conteúdo.",
        "- Uma URL listada não comprova disponibilidade, autorização de reprodução ou situação de direitos autorais.",
        "- A playlist pode mudar entre coletas; este relatório representa somente a resposta obtida nesta execução.",
        "- A auditoria não verifica conteúdo visual, classificação etária nem direitos autorais.",
        "",
        "## Próxima etapa recomendada",
        "",
        "Comparar identificadores e títulos com a integração Xtream documentada pelo Archive Watch. Só depois selecionar até 20 registros para o piloto, com revisão independente de segurança e direitos.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Audita uma playlist M3U sem baixar vídeos.")
    parser.add_argument("--url", default=SOURCE_URL, help="URL da playlist")
    parser.add_argument("--input", help="Arquivo M3U local para teste")
    parser.add_argument("--output", default="reports/M3U-AUDIT.md", help="Caminho do relatório")
    args = parser.parse_args()

    try:
        if args.input:
            data = Path(args.input).read_bytes()
            content_type = "arquivo local"
            final_url = args.input
        else:
            data, content_type, final_url = fetch_playlist(args.url)

        stripped = data.lstrip().lower()
        if stripped.startswith(b"<!doctype html") or stripped.startswith(b"<html"):
            raise RuntimeError("A fonte retornou HTML, não o conteúdo bruto de uma playlist M3U.")

        records, parse_info = parse_playlist(data)
        if not parse_info["header_present"] and parse_info["extinf_count"] == 0:
            preview = data[:240].decode("utf-8-sig", errors="replace")
            preview = re.sub(r"""https?://[^\\s"']+""", "[URL REDIGIDA]", preview)
            raise RuntimeError(
                "Resposta não contém #EXTM3U nem linhas #EXTINF. "
                f"Content-Type: {content_type}. Prévia segura: {preview!r}"
            )
        stats = analyze(records)
        report = render_report(data, content_type, final_url, parse_info, stats)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(report, encoding="utf-8")
        print(f"Relatório salvo em {output}")
        print(f"Entradas pareadas: {stats['total_entries']}")
        print(f"Classificação: {stats['types']}")
        return 0
    except (OSError, urllib.error.URLError, RuntimeError, ValueError) as exc:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        diagnostic = "\n".join([
            "# Auditoria técnica da playlist M3U — Archive Watch",
            "",
            "- **Status:** FALHA NA COLETA/VALIDAÇÃO",
            f"- **Data:** {fetched_at}",
            f"- **Fonte:** {args.url}",
            f"- **Motivo:** {exc}",
            "",
            "Nenhuma contagem foi declarada porque a resposta não foi validada como M3U.",
            "Nenhum vídeo foi baixado ou reproduzido.",
            "",
            "## Próxima investigação",
            "",
            "Inspecionar a resposta HTTP e o formato real fornecido pelo servidor antes de ajustar o parser.",
            "",
        ])
        output.write_text(diagnostic, encoding="utf-8")
        print(f"DIAGNÓSTICO salvo em {output}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
