#!/usr/bin/env python3
"""
capture_evidence.py — fetch the live response body for a broken source so the
resolver has concrete evidence (the new HTML/JSON) to repair against.

Writes:
  --out       the raw response body (HTML or JSON) used as LLM evidence
  --kt-out    the path to the source's main .kt file (from sources.json 'kt_file'),
              prefixed with --repo-root so CI can locate it in the extensions repo
  --type-out  'html' or 'json' (the source type, for the resolver's prompt branch)
"""
from __future__ import annotations

import argparse
import json
import os

from detector import fetch, DEFAULT_UA


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="sources.json")
    ap.add_argument("--source", required=True)
    ap.add_argument("--repo-root", default="extensions-source",
                    help="path to the cloned extensions repo (prefix for kt_file)")
    ap.add_argument("--out", default="evidence.txt")
    ap.add_argument("--kt-out", default="kt_path.txt")
    ap.add_argument("--type-out", default="src_type.txt")
    args = ap.parse_args()

    config = json.load(open(args.config))
    src = next((s for s in config["sources"] if s["id"] == args.source), None)
    if not src:
        raise SystemExit(f"source '{args.source}' not found in {args.config}")

    check = src["checks"][0]
    headers = {"User-Agent": src.get("user_agent", DEFAULT_UA), **src.get("headers", {})}
    resp = fetch(check["url"], headers, timeout=config.get("timeout", 25))
    body = resp["body"].decode("utf-8", "replace")

    with open(args.out, "w") as f:
        f.write(body)
    with open(args.kt_out, "w") as f:
        f.write(os.path.join(args.repo_root, src["kt_file"]))
    with open(args.type_out, "w") as f:
        f.write(src["type"])

    print(f"evidence: {len(body)} bytes from {check['url']} (status {resp['status']})")
    print(f"kt_file:  {os.path.join(args.repo_root, src['kt_file'])}")
    print(f"type:     {src['type']}")


if __name__ == "__main__":
    main()
