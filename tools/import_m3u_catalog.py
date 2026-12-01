#!/usr/bin/env python3
"""Importa metadados M3U para um catálogo de revisão, sem URLs de reprodução."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

SOURCE_URL = "https://archivewatch.org/feeds/archivewatch.m3u"
MAX_BYTES = 50 * 1024 * 1024
USER_AGENT = "CLASSIC-FILMES-Catalog-Ingest/1.0"
ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)="([^"]*)"')
EPISODE_RE = re.compile(r"\bS\d{1,2}\s*E\d{1,2}\b|\bSeason\s+\d+\b|\bEpisode\s+\d+\b", re.I)


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "audio/x-mpegurl, application/vnd.apple.mpegurl, text/plain, */*"})
    with urllib.request.urlopen(req, timeout=60) as response:
        if response.status != 200:
            raise RuntimeError(f"HTTP inesperado: {response.status}")
        data = response.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        raise RuntimeError("Resposta vazia ou maior que o limite de 50 MiB.")
    probe = data.lstrip()[:100].lower()
    if probe.startswith(b"<!doctype html") or probe.startswith(b"<html"):
        raise RuntimeError("A fonte retornou HTML, não M3U.")
    return data


def classify(title: str, group: str) -> str:
    g, t = group.casefold(), title.casefold()
    if any(x in g for x in ("live channels", "live channel", "tv channels", "tv channel", "canais ao vivo")):
        return "live_channel"
    if EPISODE_RE.search(title) or any(x in g for x in ("series", "serial", "episod", "season", "série", "serie")):
        return "series"
    if any(x in g for x in ("documentar", "documentary", "newsreel")):
        return "documentary"
    if any(x in g for x in ("cartoon", "animated film", "animation", "animação", "animacao")):
        return "cartoon"
    if any(x in g for x in ("movie", "movies", "film", "films", "feature", "cinema", "filme", "filmes", "short", "ephemeral", "silent")):
        return "movie"
    if "channel" in g or "canais" in g:
        return "live_channel"
    return "unclassified"


def parse(data: bytes):
    lines = data.decode("utf-8-sig", errors="replace").splitlines()
    records, pending = [], None
    for line_no, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            if pending is not None:
                raise RuntimeError(f"EXTINF sem URL antes da linha {line_no}.")
            header, comma, display = line.partition(",")
            duration_match = re.match(r"#EXTINF:([^ ]+)", header)
            pending = {
                "extinf": line,
                "title": display.strip() if comma else "",
                "duration": duration_match.group(1) if duration_match else "",
                "attrs": dict(ATTR_RE.findall(header)),
                "line": line_no,
            }
        elif not line.startswith("#") and pending is not None:
            # A URL de reprodução é deliberadamente descartada.
            records.append(pending)
            pending = None
    if pending is not None:
        raise RuntimeError("Último EXTINF não possui linha de origem correspondente.")
    if not records:
        raise RuntimeError("Nenhuma entrada EXTINF/URL foi encontrada.")
    return records, len(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=SOURCE_URL)
    ap.add_argument("--output", default="catalog/archivewatch/catalog.jsonl")
    ap.add_argument("--manifest", default="catalog/archivewatch/manifest.json")
    args = ap.parse_args()

    data = fetch(args.url)
    parsed, line_count = parse(data)
    collected = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    source_hash = hashlib.sha256(data).hexdigest()
    seen = Counter()
    type_counts = Counter()
    group_counts = Counter()
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)

    with out.open("w", encoding="utf-8", newline="\n") as fp:
        for item in parsed:
            a = item["attrs"]
            title = item["title"] or a.get("tvg-name", "").strip() or "(sem título)"
            group = a.get("group-title", "").strip()
            kind = classify(title, group)
            source_item_id = a.get("tvg-id", "").strip() or None
            fingerprint = hashlib.sha256(item["extinf"].encode("utf-8")).hexdigest()
            occurrence = seen[fingerprint]
            seen[fingerprint] += 1
            catalog_id = hashlib.sha256(f"{fingerprint}:{occurrence}".encode("ascii")).hexdigest()[:24]
            logo = a.get("tvg-logo", "").strip()
            if logo and urlparse(logo).scheme not in ("https", "http"):
                logo = ""
            record = {
                "catalog_id": catalog_id,
                "title": title,
                "content_type": kind,
                "group": group or None,
                "duration_seconds": int(item["duration"]) if item["duration"].lstrip("-").isdigit() and int(item["duration"]) >= 0 else None,
                "source": "archivewatch_m3u",
                "source_feed": args.url,
                "source_item_id": source_item_id,
                "source_name": a.get("tvg-name") or None,
                "poster_url": logo or None,
                "source_metadata_sha256": fingerprint,
                "collected_at": collected,
                "rights_status": "RIGHTS_PENDING",
                "rights_evidence_url": None,
                "rights_checked_at": None,
                "playback_enabled": False,
                "playback_url": None,
            }
            fp.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
            type_counts[kind] += 1
            group_counts[group or "(sem group-title)"] += 1

    manifest = {
        "catalog": "CLASSIC-FILMES / Archive Watch",
        "schema_version": 1,
        "source_feed": args.url,
        "collected_at": collected,
        "source_sha256": source_hash,
        "source_bytes": len(data),
        "source_lines": line_count,
        "records_imported": len(parsed),
        "records_exported": sum(type_counts.values()),
        "content_type_counts": dict(sorted(type_counts.items())),
        "top_groups": [{"group": k, "count": v} for k, v in group_counts.most_common(30)],
        "rights_policy": {
            "default_status": "RIGHTS_PENDING",
            "playback_default": False,
            "allowed_release_statuses": ["PUBLIC_DOMAIN_VERIFIED", "LICENSE_VERIFIED"],
            "never_import_playback_urls": True,
        },
        "deduplication": "Preserva cada entrada da fonte; catalog_id determinístico por metadado EXTINF e ocorrência idêntica.",
        "privacy": "URLs de reprodução da M3U são descartadas e nunca gravadas no catálogo.",
        "files": {"records": args.output, "format": "JSON Lines (UTF-8)"},
    }
    Path(args.manifest).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"records_imported": len(parsed), "types": dict(type_counts), "source_sha256": source_hash}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"IMPORTAÇÃO INTERROMPIDA: {exc}", file=sys.stderr)
        raise SystemExit(1)
