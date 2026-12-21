"""Fail if the repository contains something that looks like a committed secret.

Checks (no network, no dependencies):
  1. Known credential formats (Groq, OpenAI-style, AWS, GitHub, Slack, PEM private keys).
  2. A real ``.env`` file (only ``.env.example`` may exist).
  3. Every secret-looking key in ``.env.example`` is empty or an obvious placeholder.

Usage:  python scripts/check_secrets.py [root]      (exit code 1 = findings)
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "dist", "__pycache__", ".pytest_cache", ".venv", "venv", "storage", "data"}
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".mp4", ".mkv", ".mov", ".zip", ".woff", ".woff2", ".pyc", ".lock"}
PATTERNS = {
    "Groq API key": re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    "OpenAI-style key": re.compile(r"\bsk-[A-Za-z0-9]{20,}"),
    "AWS access key id": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    "Slack token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    "Private key block": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
}
SECRET_KEY_NAMES = re.compile(r"(SECRET|PASSWORD|API_KEY|ACCESS_KEY|TOKEN)", re.IGNORECASE)
PLACEHOLDER = re.compile(r"replace-with|change-me|your-|example|placeholder|<.*>", re.IGNORECASE)


def scan(root: Path) -> list[str]:
    findings: list[str] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts) or not path.is_file() or path.suffix.lower() in SKIP_SUFFIXES:
            continue
        if path.name == ".env" or (path.name.startswith(".env.") and path.name != ".env.example"):
            findings.append(f"{rel}: environment file must not be committed")
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for label, pattern in PATTERNS.items():
            if pattern.search(text):
                findings.append(f"{rel}: looks like a {label}")

    example = root / ".env.example"
    if example.is_file():
        for number, line in enumerate(example.read_text(encoding="utf-8").splitlines(), start=1):
            if "=" not in line or line.lstrip().startswith("#"):
                continue
            key, _, value = line.partition("=")
            value = value.strip()
            if SECRET_KEY_NAMES.search(key) and value and not PLACEHOLDER.search(value):
                # numeric/boolean tuning knobs that merely contain "TOKEN" in the name are fine
                if re.fullmatch(r"\d+|true|false", value, re.IGNORECASE):
                    continue
                findings.append(f".env.example:{number}: {key.strip()} must be empty or a placeholder")
    return findings


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    findings = scan(root)
    if findings:
        print("Possible secrets / unsafe configuration found:")
        for finding in findings:
            print(f"  - {finding}")
        return 1
    print("check_secrets: no committed secrets found.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
