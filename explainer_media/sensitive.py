"""Second net before narration text is sent to Microsoft TTS.

The built-in rules are generic. Organisation-specific names go in config.toml `block_patterns`.
"""

import re

INTERNAL_HOST = re.compile(
    r"(?i)\b(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+"
    r"(?:lan|local|internal|intranet|corp|localdomain|home\.arpa)\b"
)
PRIVATE_IP = re.compile(
    r"\b(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}\b"
)
INTERNAL_URL = re.compile(
    r"(?i)\bhttps?://(?:"
    r"localhost|127\.0\.0\.1|"
    r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
    r"172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|"
    r"192\.168\.\d{1,3}\.\d{1,3}|"
    r"[a-z0-9.-]+\.(?:lan|local|internal|intranet|corp)"
    r")(?::\d+)?(?:/[^\s]*)?"
)
TOKEN = re.compile(
    r"(?:"
    r"\beyJ[a-zA-Z0-9_-]{8,}\.[a-zA-Z0-9_-]{8,}\.[a-zA-Z0-9_-]{8,}\b|"
    r"\b(?:sk-|ghp_|gho_|github_pat_|glpat-|xox[baprs]-|hvs\.|AKIA|AIza)[A-Za-z0-9_\-]{8,}\b|"
    r"\b[a-fA-F0-9]{48,}\b"
    r")"
)
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
EMAIL = re.compile(r"(?i)\b[a-z0-9._%+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b")

BUILT_IN = (
    ("internal_host", INTERNAL_HOST),
    ("private_ip", PRIVATE_IP),
    ("internal_url", INTERNAL_URL),
    ("token", TOKEN),
    ("private_key", PRIVATE_KEY),
    ("email", EMAIL),
)
MASKED = {"token", "private_key"}


class SensitiveText(Exception):
    def __init__(self, hits: list[dict]):
        self.hits = hits
        places = "; ".join(f"beat {hit['beat']} sentence {hit['sentence']}: {hit['rule']} '{hit['match']}'" for hit in hits)
        super().__init__(
            f"narration rejected before sending to the narration provider: {places}. "
            "Rewrite the sentence, or give it a `say` field with the spoken form, "
            "or pass allow_sensitive=true if this text may leave the machine."
        )


def compile_patterns(patterns) -> list[tuple[str, re.Pattern]]:
    rules = list(BUILT_IN)
    for index, pattern in enumerate(patterns or ()):
        try:
            rules.append((f"custom_{index + 1}", re.compile(pattern)))
        except re.error as exc:
            raise ValueError(f"block_patterns[{index}] is not a valid regular expression: {exc}") from exc
    return rules


def _show(rule: str, match: str) -> str:
    if rule in MASKED:
        return match[:4] + "…"
    return match


def scan_sentence(text: str, rules=None) -> list[tuple[str, str]]:
    found = []
    for rule, pattern in rules or BUILT_IN:
        for match in pattern.finditer(text):
            found.append((rule, _show(rule, match.group(0))))
    return found


def scan_beats(beats: list[dict], rules=None) -> list[dict]:
    hits = []
    for beat in beats:
        for index, sentence in enumerate(beat.get("s") or []):
            text = f"{sentence.get('sub', '')}\n{sentence.get('say', '')}"
            for rule, shown in scan_sentence(text, rules):
                hits.append({
                    "beat": beat.get("id", ""),
                    "sentence": index,
                    "rule": rule,
                    "match": shown,
                })
    return hits
