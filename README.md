# Caption Timeline Audit

A dependency-free, offline command-line validator for an intentionally small plain-text subset of SubRip (SRT) and WebVTT captions. It detects malformed structure, exact-millisecond timing problems, nested overlaps, out-of-order cues, caption gaps, overlong lines, reading-speed estimates, and subtitle overruns against a supplied media duration.

No provider, transcription, network request, account, video upload, API key, external service, or audio analysis is involved.

## Run

Requires Python 3.10 or later.

~~~sh
python caption_audit.py examples/lighthouse.srt
python caption_audit.py examples/lighthouse.vtt --media-end-ms 4500 --strict
python -m unittest discover -s tests -v
~~~

The included fictional examples each yield two cues, zero errors, zero warnings and a final end of 4,500 ms. The command emits JSON containing findings with one-based cue indexes, maximum reading-speed estimate, error and warning counts. Exit code 0: valid; 1: validation error (or warnings under --strict); 2: malformed/unsupported or unreadable file, or invalid configuration.

## Supported subset

- UTF-8 text up to 5 MB, optional UTF-8 BOM and LF/CRLF. At most 100,000 cues.
- SRT: sequential positive decimal identifiers beginning at 1, HH:MM:SS,mmm timestamps.
- VTT: WEBVTT standalone first line, blank line, then cues with optional unique identifiers, MM:SS.mmm or HH:MM:SS.mmm timestamps.
- Timing lines require one space either side of "-->". Cue settings, NOTE/STYLE/REGION, markup, mixed formats and inline timestamps are rejected deliberately rather than silently misinterpreted.
- Nonblank caption lines required, separated by blank lines.
- Integer millisecond comparison; every cue must have a strictly positive duration. Out-of-order cues, overlaps and cues exceeding a supplied --media-end-ms are errors.
- Warning thresholds are configurable. Defaults: above 20 Unicode code points/sec (whitespace collapsed), over 42 code points per line, over two lines, gap above 2,000 ms including start/end if media duration supplied, and cue duration outside 500–7,000 ms.

## Limitations

Code points are not grapheme clusters, words, phonemes or pixels. These readability thresholds are heuristics, not universal accessibility rules, and gaps may be intentional. The audit does not judge caption accuracy, timing against spoken audio, rendering, language, accessibility compliance, media frames, or copyright. Review the actual video and audio. This implementation does not parse the full WebVTT specification.

The examples are original fictional text, not client records or actual footage. MIT licensed.
