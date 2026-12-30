"""Local audit for a documented plain-text subset of SRT and WebVTT captions."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys

MAX_FILE = 5_000_000
MAX_CUES = 100_000
SRT_TS = re.compile(r"^(\d{2,}):([0-5]\d):([0-5]\d),(\d{3})$", re.ASCII)
VTT_TS = re.compile(r"^(?:(\d{2,}):)?([0-5]\d):([0-5]\d)\.(\d{3})$", re.ASCII)
SRT_ID = re.compile(r"^[1-9][0-9]*$", re.ASCII)


@dataclass(frozen=True)
class Cue:
    identifier: str
    start_ms: int
    end_ms: int
    lines: tuple[str, ...]


class ParseError(ValueError):
    """Input does not use the supported caption subset."""


def timestamp(value, fmt):
    rx = SRT_TS if fmt == "srt" else VTT_TS
    match = rx.fullmatch(value)
    if not match:
        raise ParseError("Invalid timestamp")
    h, m, s, ms = match.groups()
    if h is not None and len(h) > 4:
        raise ParseError("Hours exceed four digits")
    return ((int(h or 0) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms)


def _split_blocks(text):
    blocks = []
    current = []
    for line in text.split("\n"):
        if line.strip():
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    return blocks


def parse(text, fmt):
    if fmt not in ("srt", "vtt"):
        raise ParseError("Format must be srt or vtt")
    if not isinstance(text, str):
        raise ParseError("Input must be decoded text")
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if any((ord(c) < 32 and c not in "\n\t") or 0xD800 <= ord(c) <= 0xDFFF for c in text):
        raise ParseError("Unexpected control or surrogate code point")
    if fmt == "vtt":
        header, sep, remainder = text.partition("\n")
        if header != "WEBVTT" or not sep or not remainder.startswith("\n"):
            raise ParseError("Expected standalone WEBVTT header followed by a blank line")
        text = remainder
    blocks = _split_blocks(text)
    if not 1 <= len(blocks) <= MAX_CUES:
        raise ParseError("Expected 1–100000 caption cues")
    result = []
    ids = set()
    for i, lines in enumerate(blocks, 1):
        if fmt == "srt":
            if not SRT_ID.fullmatch(lines[0]) or lines[0] != str(i):
                raise ParseError(f"Cue {i}: SRT sequence number must be {i}")
            identifier = lines[0]
            timing_index = 1
        else:
            if lines[0].split(maxsplit=1)[0] in ("NOTE", "STYLE", "REGION"):
                raise ParseError(f"Cue {i}: WebVTT metadata blocks unsupported")
            timing_index = int("-->" not in lines[0])
            identifier = lines[0] if timing_index else f"@anonymous-{i}"
            if timing_index and (identifier.startswith("@anonymous-") or len(identifier) > 128):
                raise ParseError(f"Cue {i}: invalid or reserved identifier")
        if identifier in ids:
            raise ParseError(f"Cue {i}: duplicate identifier")
        ids.add(identifier)
        if len(lines) <= timing_index + 1:
            raise ParseError(f"Cue {i}: timing and nonblank text required")
        timing = re.fullmatch(r"(\S+) --> (\S+)", lines[timing_index])
        if not timing:
            raise ParseError(f"Cue {i}: expected plain timing line; settings unsupported")
        try:
            start, end = (timestamp(value, fmt) for value in timing.groups())
        except ParseError as exc:
            raise ParseError(f"Cue {i}: {exc}") from exc
        body = tuple(lines[timing_index + 1:])
        if any("<" in line or ">" in line or "-->" in line for line in body):
            raise ParseError(f"Cue {i}: markup, comments or embedded timing not supported")
        result.append(Cue(identifier, start, end, body))
    return result


def audit(cues, *, max_cps=20.0, max_line_chars=42, max_lines=2, max_gap_ms=2000,
          min_duration_ms=500, max_duration_ms=7000, media_end_ms=None):
    if not cues:
        raise ValueError("At least one cue is required")
    if not 0 < max_cps <= 1000 or max_line_chars <= 0 or max_lines <= 0:
        raise ValueError("Readability thresholds must be positive; max_cps <= 1000")
    if max_gap_ms < 0 or not 0 < min_duration_ms <= max_duration_ms:
        raise ValueError("Invalid timing thresholds")
    if media_end_ms is not None and media_end_ms <= 0:
        raise ValueError("media_end_ms must be positive")
    findings = []
    latest_end = 0
    last_start = -1
    max_seen_cps = 0.0

    def flag(index, code, severity, description):
        findings.append({"cue_index": index, "code": code, "severity": severity, "message": description})

    for i, cue in enumerate(cues, 1):
        start, end = cue.start_ms, cue.end_ms
        duration = end - start
        if start < last_start:
            flag(i, "ORDER", "error", "Cue starts before the previous cue")
        if start < latest_end:
            flag(i, "OVERLAP", "error", "Cue starts before an earlier cue has ended")
        elif start - latest_end > max_gap_ms:
            flag(i, "GAP", "warning", f"Uncaptioned gap of {start - latest_end} ms")
        if duration <= 0:
            flag(i, "DURATION", "error", "End must be greater than start")
        else:
            if not min_duration_ms <= duration <= max_duration_ms:
                flag(i, "DURATION_RANGE", "warning", "Cue duration outside configured range")
            # Collapse whitespace, count Unicode code points including internal spaces.
            count = len(" ".join(" ".join(cue.lines).split()))
            cps = count * 1000 / duration
            max_seen_cps = max(max_seen_cps, cps)
            if cps > max_cps:
                flag(i, "CPS", "warning", f"Reading speed {cps:.2f} exceeds {max_cps:g} code points/sec")
        if len(cue.lines) > max_lines:
            flag(i, "LINE_COUNT", "warning", f"More than {max_lines} text lines")
        if any(len(line) > max_line_chars for line in cue.lines):
            flag(i, "LINE_LENGTH", "warning", f"A line exceeds {max_line_chars} code points")
        if media_end_ms is not None and end > media_end_ms:
            flag(i, "MEDIA_END", "error", "Cue extends beyond supplied media end")
        last_start = start
        latest_end = max(latest_end, end)
    if media_end_ms is not None and media_end_ms - latest_end > max_gap_ms:
        flag(None, "TRAILING_GAP", "warning", f"Uncaptioned trailing gap of {media_end_ms - latest_end} ms")
    errors = sum(f["severity"] == "error" for f in findings)
    return {"valid": errors == 0, "cue_count": len(cues), "last_end_ms": latest_end,
            "max_cps": round(max_seen_cps, 2), "errors": errors,
            "warnings": len(findings) - errors, "findings": findings}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captions", type=Path)
    parser.add_argument("--format", choices=("srt", "vtt"), help="Otherwise infer from filename")
    parser.add_argument("--max-cps", type=float, default=20.0)
    parser.add_argument("--max-line-chars", type=int, default=42)
    parser.add_argument("--max-lines", type=int, default=2)
    parser.add_argument("--max-gap-ms", type=int, default=2000)
    parser.add_argument("--min-duration-ms", type=int, default=500)
    parser.add_argument("--max-duration-ms", type=int, default=7000)
    parser.add_argument("--media-end-ms", type=int)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)
    try:
        with args.captions.open("rb") as stream:
            raw = stream.read(MAX_FILE + 1)
        if len(raw) > MAX_FILE:
            raise ParseError("File exceeds 5 MB")
        fmt = args.format or args.captions.suffix.removeprefix(".").lower()
        cues = parse(raw.decode("utf-8-sig"), fmt)
        result = audit(cues, max_cps=args.max_cps, max_line_chars=args.max_line_chars,
                       max_lines=args.max_lines, max_gap_ms=args.max_gap_ms,
                       min_duration_ms=args.min_duration_ms, max_duration_ms=args.max_duration_ms,
                       media_end_ms=args.media_end_ms)
    except (OSError, UnicodeError, ValueError) as exc:
        print(json.dumps({"valid": False, "transport_error": str(exc)}, ensure_ascii=True))
        return 2
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return int(not result["valid"] or (args.strict and result["warnings"] > 0))


if __name__ == "__main__":
    sys.exit(main())
