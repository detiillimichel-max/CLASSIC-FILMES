#!/usr/bin/env python3
"""Pesquisa candidatos de evidência de direitos; nunca aprova nem libera reprodução."""
from __future__ import annotations

import argparse
import concurrent.futures
import email.utils
import json
import random
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

UA = "CLASSIC-FILMES-RightsResearch/1.1 (metadata research; contact via GitHub repository)"
_lock = threading.Lock()
_host_locks: dict[str, threading.Lock] = {}
_last_request: dict[str, float] = {}
_cache: dict[tuple[str, str], dict] = {}
CACHE_PATH = Path("rights/cache/search-cache.jsonl")
RETRYABLE_HTTP = {429, 500, 502, 503, 504}
PROVIDER_POLICY = {
    "archive.org": {"interval": 1.0, "timeout": 35, "retries": 3},
    "loc.gov": {"interval": 1.5, "timeout": 45, "retries": 3},
    "wikidata": {"interval": 2.0, "timeout": 45, "retries": 3},
}


def norm(value: str) -> str:
    value = re.sub(r"\\[[^\\]]*\\]|\\([^)]*\\)", " ", value or "")
    value = re.sub(r"\\b(19|20)\\d{2}\\b", " ", value)
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            parsed = email.utils.parsedate_to_datetime(value)
            return max(0.0, (parsed - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def request_json(url: str, host_key: str) -> dict:
    policy = PROVIDER_POLICY[host_key]
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
    })
    with _lock:
        host_lock = _host_locks.setdefault(host_key, threading.Lock())

    # Um único pedido ativo por provedor. O intervalo é aplicado entre pedidos,
    # e a trava permanece durante a resposta para impedir rajadas concorrentes.
    with host_lock:
        last_error: Exception | None = None
        for attempt in range(policy["retries"] + 1):
            wait = policy["interval"] - (time.monotonic() - _last_request.get(host_key, 0.0))
            if wait > 0:
                time.sleep(wait)
            _last_request[host_key] = time.monotonic()
            retry_delay = None
            try:
                with urllib.request.urlopen(req, timeout=policy["timeout"]) as response:
                    if response.status != 200:
                        raise RuntimeError(f"HTTP {response.status}")
                    raw = response.read(4 * 1024 * 1024)
                    return json.loads(raw.decode("utf-8", "replace"))
            except urllib.error.HTTPError as exc:
                last_error = exc
                retry_delay = _retry_after(exc.headers.get("Retry-After"))
                if exc.code not in RETRYABLE_HTTP:
                    raise
            except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as exc:
                last_error = exc
            if attempt >= policy["retries"]:
                break
            backoff = min(60.0, 2.0 ** (attempt + 1)) + random.uniform(0.2, 1.0)
            time.sleep(min(120.0, max(backoff, retry_delay or 0.0)))
        raise RuntimeError(
            f"{type(last_error).__name__}: {last_error}; tentativas={policy['retries'] + 1}"
        ) from last_error


def cached_search(provider: str, title: str, fn):
    key = (provider, norm(title))
    with _lock:
        cached = _cache.get(key)
    if cached and cached.get("ok"):
        return {**cached, "cache_hit": True, "elapsed_seconds": 0.0}
    started = time.monotonic()
    try:
        result = fn()
        item = {
            "ok": True, "results": result, "cache_hit": False,
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
        # Apenas respostas bem-sucedidas entram no cache. Falhas transitórias
        # precisam ser tentadas novamente na próxima execução.
        with _lock:
            _cache[key] = item
        return item
    except Exception as exc:
        return {
            "ok": False, "error": str(exc)[:500], "results": [],
            "cache_hit": False, "elapsed_seconds": round(time.monotonic() - started, 3),
        }


def internet_archive(title: str) -> dict:
    def run():
        q = 'title:"' + title.replace('"', " ")[:180] + '" AND mediatype:movies'
        params = urllib.parse.urlencode({
            "q": q, "fl[]": ["identifier", "title", "date", "year", "creator", "rights", "licenseurl", "description"],
            "rows": 5, "page": 1, "output": "json"
        }, doseq=True)
        data = request_json("https://archive.org/advancedsearch.php?" + params, "archive.org")
        docs = data.get("response", {}).get("docs", [])
        return [{
            "provider": "Internet Archive", "identifier": d.get("identifier"),
            "title": d.get("title"), "year": d.get("year") or d.get("date"),
            "creator": d.get("creator"), "rights_statement": d.get("rights"),
            "license_url": d.get("licenseurl"),
            "record_url": "https://archive.org/details/" + str(d.get("identifier", "")),
            "evidence_type": "catalog_metadata_only",
        } for d in docs]
    return cached_search("internet_archive", title, run)


def loc_search(title: str) -> dict:
    def run():
        params = urllib.parse.urlencode({"fo": "json", "q": title[:180], "c": 5})
        data = request_json("https://www.loc.gov/film-and-videos/?" + params, "loc.gov")
        return [{
            "provider": "Library of Congress", "title": d.get("title"),
            "date": d.get("date"), "creator": d.get("contributor"),
            "rights_statement": d.get("rights"), "record_url": d.get("id"),
            "evidence_type": "catalog_metadata_only",
        } for d in data.get("results", [])[:5]]
    return cached_search("library_of_congress", title, run)


def wikidata_search(title: str) -> dict:
    def run():
        params = urllib.parse.urlencode({
            "action": "wbsearchentities", "search": title[:180], "language": "en",
            "format": "json", "limit": 5, "type": "item"
        })
        data = request_json("https://www.wikidata.org/w/api.php?" + params, "wikidata")
        return [{
            "provider": "Wikidata", "title": d.get("label"),
            "description": d.get("description"), "record_url": d.get("url"),
            "evidence_type": "identity_candidate_only",
        } for d in data.get("search", [])[:5]]
    return cached_search("wikidata", title, run)


def load_records(path: Path, limit: int):
    with path.open(encoding="utf-8") as fp:
        for i, line in enumerate(fp):
            if limit and i >= limit:
                break
            if line.strip():
                yield json.loads(line)


def load_cache():
    if not CACHE_PATH.exists():
        return
    with CACHE_PATH.open(encoding="utf-8") as fp:
        for line in fp:
            if not line.strip():
                continue
            item = json.loads(line)
            # Ignora falhas gravadas por versões antigas do motor.
            if item.get("ok") is True:
                _cache[(item["provider"], item["normalized_title"])] = {
                    "ok": True, "results": item.get("results", []),
                }


def save_cache():
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CACHE_PATH.open("w", encoding="utf-8") as fp:
        for (provider, title), value in sorted(_cache.items()):
            if value.get("ok"):
                fp.write(json.dumps({
                    "provider": provider, "normalized_title": title,
                    "ok": True, "results": value.get("results", []),
                }, ensure_ascii=False, separators=(",", ":")) + "\\n")


def research_one(record: dict) -> dict:
    title = str(record.get("title") or "").strip()
    if not title or title == "(sem título)":
        return {"catalog_id": record.get("catalog_id"), "title": title,
                "status": "NEEDS_IDENTIFICATION", "matches": [], "checked_at": now()}
    providers = {
        "internet_archive": internet_archive,
        "library_of_congress": loc_search,
        "wikidata": wikidata_search,
    }
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(fn, title): name for name, fn in providers.items()}
        for future in concurrent.futures.as_completed(futures):
            results[futures[future]] = future.result()

    matches = []
    target = norm(title)
    diagnostics = {}
    for provider, response in results.items():
        diagnostics[provider] = {
            "status": "OK" if response.get("ok") else "ERROR",
            "result_count": len(response.get("results", [])),
            "elapsed_seconds": response.get("elapsed_seconds"),
            "cache_hit": response.get("cache_hit", False),
        }
        if not response.get("ok"):
            diagnostics[provider]["error"] = response.get("error")
        for candidate in response.get("results", []):
            candidate_title = norm(str(candidate.get("title") or ""))
            exact = bool(target and candidate_title == target)
            contains = bool(target and (target in candidate_title or candidate_title in target))
            candidate["title_match"] = "exact" if exact else ("possible" if contains else "weak")
            candidate["provider_key"] = provider
            matches.append(candidate)

    matches.sort(key=lambda x: {"exact": 0, "possible": 1, "weak": 2}[x["title_match"]])
    errors = {k: v.get("error") for k, v in results.items() if not v.get("ok")}
    exact_count = sum(1 for x in matches if x["title_match"] == "exact")
    status = "CANDIDATES_FOUND" if matches else ("SOURCE_ERROR" if errors else "NO_MATCH_FOUND")
    return {
        "catalog_id": record.get("catalog_id"), "title": title,
        "source_year_hint": record.get("year"), "status": status,
        "exact_title_candidates": exact_count, "matches": matches,
        "provider_errors": errors, "provider_diagnostics": diagnostics,
        "checked_at": now(), "rights_decision": "HUMAN_REVIEW_REQUIRED",
        "playback_enabled": False,
    }


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="catalog/archivewatch/catalog.jsonl")
    ap.add_argument("--output", default="rights/evidence.jsonl")
    ap.add_argument("--summary", default="rights/research-manifest.json")
    ap.add_argument("--limit", type=int, default=100, help="0 processa todo o catálogo")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    if args.workers < 1 or args.workers > 8:
        raise ValueError("--workers deve ficar entre 1 e 8")
    load_cache()
    records = list(load_records(Path(args.input), args.limit))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    with output.open("w", encoding="utf-8") as fp:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(research_one, r) for r in records]
            for future in concurrent.futures.as_completed(futures):
                result = future.result()
                fp.write(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\\n")
                counts[result["status"]] += 1
    save_cache()
    manifest = {
        "project": "CLASSIC-FILMES", "created_at": now(),
        "input_records": len(records), "workers": args.workers,
        "provider_policy": PROVIDER_POLICY,
        "providers": ["Internet Archive Advanced Search", "Library of Congress loc.gov API", "Wikidata Entity Search"],
        "result_counts": dict(sorted(counts.items())),
        "provider_error_counts": {},
        "rights_policy": {
            "automatic_approval": False, "default_decision": "HUMAN_REVIEW_REQUIRED",
            "playback_enabled": False, "catalog_rights_status_unchanged": True,
        },
        "output": args.output, "cache": str(CACHE_PATH),
        "notice": "Resultados são candidatos de identificação/metadados, não prova jurídica de domínio público ou licença."
    }
    # Totais por provedor são derivados das linhas efetivamente gravadas.
    provider_errors = Counter()
    with output.open(encoding="utf-8") as fp:
        for line in fp:
            row = json.loads(line)
            for provider, diag in row.get("provider_diagnostics", {}).items():
                if diag.get("status") == "ERROR":
                    provider_errors[provider] += 1
    manifest["provider_error_counts"] = dict(provider_errors)
    Path(args.summary).parent.mkdir(parents=True, exist_ok=True)
    Path(args.summary).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"PESQUISA INTERROMPIDA: {exc}", file=sys.stderr)
        raise SystemExit(1)
