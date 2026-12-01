#!/usr/bin/env python3
"""Audita disponibilidade e sinais de licença no Internet Archive sem baixar mídia.

Não gera links de reprodução e nunca habilita playback. Saídas são evidências
técnicas para revisão posterior, separadas da decisão jurídica.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import random
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

BASE = "https://archive.org/metadata/"
UA = "CLASSIC-FILMES-MediaAvailabilityAudit/1.0 (metadata-only)"
LOCK = threading.Lock()
LAST_REQUEST = 0.0
CACHE_PATH = Path("availability/cache/metadata-cache.jsonl")
MEDIA_EXTENSIONS = {".mp4", ".m4v", ".ogv", ".ogg", ".webm", ".mkv", ".avi", ".mov", ".mpeg", ".mpg", ".m3u8"}
RETRYABLE = {429, 500, 502, 503, 504}


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def request_json(identifier: str, timeout: int = 45, interval: float = 1.0) -> dict:
    global LAST_REQUEST
    url = BASE + urllib.parse.quote(identifier, safe="")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with LOCK:
        for attempt in range(4):
            wait = interval - (time.monotonic() - LAST_REQUEST)
            if wait > 0:
                time.sleep(wait)
            LAST_REQUEST = time.monotonic()
            try:
                with urllib.request.urlopen(req, timeout=timeout) as response:
                    if response.status != 200:
                        raise RuntimeError(f"HTTP {response.status}")
                    return json.loads(response.read(8 * 1024 * 1024).decode("utf-8", "replace"))
            except urllib.error.HTTPError as exc:
                if exc.code not in RETRYABLE or attempt == 3:
                    raise
                retry_after = exc.headers.get("Retry-After")
                try:
                    delay = float(retry_after) if retry_after else 2 ** (attempt + 1)
                except ValueError:
                    delay = 2 ** (attempt + 1)
            except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError):
                if attempt == 3:
                    raise
                delay = 2 ** (attempt + 1)
            time.sleep(min(90, delay) + random.uniform(0.2, 0.8))
    raise RuntimeError("Consulta encerrada sem resposta")


def load_cache() -> dict:
    cache = {}
    if CACHE_PATH.exists():
        with CACHE_PATH.open(encoding="utf-8") as fp:
            for line in fp:
                if line.strip():
                    item = json.loads(line)
                    if item.get("ok"):
                        cache[item["identifier"]] = item["data"]
    return cache


def save_cache(cache: dict) -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CACHE_PATH.open("w", encoding="utf-8") as fp:
        for identifier, data in sorted(cache.items()):
            fp.write(json.dumps({"identifier": identifier, "ok": True, "data": data},
                                ensure_ascii=False, separators=(",", ":")) + "\n")


def inspect_record(record: dict, cache: dict) -> dict:
    identifier = str(record.get("source_item_id") or "").strip()
    base = {
        "catalog_id": record.get("catalog_id"),
        "title": record.get("title"),
        "identifier": identifier or None,
        "checked_at": now(),
        "rights_status_original": record.get("rights_status", "RIGHTS_PENDING"),
        "rights_decision": "HUMAN_REVIEW_REQUIRED",
        "playback_enabled": False,
        "playback_url": None,
    }
    if not identifier:
        return {**base, "availability_status": "NO_IDENTIFIER", "media_files": [], "error": None}
    try:
        data = cache.get(identifier)
        cache_hit = data is not None
        if data is None:
            data = request_json(identifier)
            cache[identifier] = data
        metadata = data.get("metadata") or {}
        files = data.get("files") or []
        media = []
        for item in files:
            name = str(item.get("name") or "")
            ext = Path(name).suffix.lower()
            fmt = str(item.get("format") or "")
            if ext in MEDIA_EXTENSIONS or any(x in fmt.lower() for x in ("mpeg", "h.264", "matroska", "ogg video", "webm", "quicktime")):
                media.append({
                    "name": name,
                    "format": fmt or None,
                    "size_bytes": int(item.get("size")) if str(item.get("size", "")).isdigit() else None,
                    "source": "Internet Archive metadata",
                    "private": str(item.get("private", "false")).lower() == "true",
                    "access_restricted": bool(item.get("access-restricted-item")),
                })
        media = [x for x in media if not x["private"]]
        license_url = metadata.get("licenseurl") or metadata.get("license_url")
        rights_text = metadata.get("rights") or metadata.get("rightsstatement")
        if media:
            status = "MEDIA_FILES_FOUND"
        else:
            status = "NO_PUBLIC_MEDIA_FILE_FOUND"
        return {
            **base,
            "availability_status": status,
            "media_file_count": len(media),
            "media_files": media[:30],
            "metadata_identifier": metadata.get("identifier"),
            "metadata_title": metadata.get("title"),
            "metadata_mediatype": metadata.get("mediatype"),
            "license_url_declared": license_url,
            "rights_statement_declared": rights_text,
            "metadata_collection": metadata.get("collection"),
            "cache_hit": cache_hit,
            "error": None,
            "notice": "Arquivo listado em metadados não confirma reprodução técnica nem autorização jurídica.",
        }
    except Exception as exc:
        return {
            **base,
            "availability_status": "SOURCE_ERROR",
            "media_file_count": 0,
            "media_files": [],
            "cache_hit": False,
            "error": f"{type(exc).__name__}: {str(exc)[:400]}",
        }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="catalog/archivewatch/catalog.jsonl")
    parser.add_argument("--output", default="availability/evidence.jsonl")
    parser.add_argument("--summary", default="availability/manifest.json")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.offset < 0 or args.limit < 1 or not 1 <= args.workers <= 8:
        parser.error("offset >= 0, limit >= 1 e workers entre 1 e 8 são obrigatórios")

    cache = load_cache()
    records = []
    with Path(args.input).open(encoding="utf-8") as fp:
        for index, line in enumerate(fp):
            if index < args.offset:
                continue
            if len(records) >= args.limit:
                break
            if line.strip():
                records.append(json.loads(line))

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    provider_errors = 0
    # A trava global garante uma única consulta ativa ao host Archive.org,
    # mesmo com vários registros em processamento.
    with output.open("w", encoding="utf-8") as fp:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(inspect_record, row, cache) for row in records]
            for future in concurrent.futures.as_completed(futures):
                result = future.result()
                fp.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n")
                counts[result["availability_status"]] += 1
                provider_errors += result["availability_status"] == "SOURCE_ERROR"

    save_cache(cache)
    manifest = {
        "project": "CLASSIC-FILMES",
        "created_at": now(),
        "input_total_expected": 50140,
        "offset": args.offset,
        "requested_limit": args.limit,
        "processed": len(records),
        "workers": args.workers,
        "result_counts": dict(sorted(counts.items())),
        "source_errors": provider_errors,
        "cache_entries": len(cache),
        "rights_policy": {
            "automatic_rights_approval": False,
            "playback_enabled": False,
            "catalog_records_modified": False,
            "default_decision": "HUMAN_REVIEW_REQUIRED",
        },
        "output": args.output,
        "notice": "Auditoria técnica de metadados apenas. Não baixa mídia, não publica URLs diretas e não determina direitos autorais.",
    }
    Path(args.summary).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
