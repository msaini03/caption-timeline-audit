import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from caption_audit import Cue, ParseError, audit, parse, timestamp

ROOT = Path(__file__).resolve().parents[1]


class CaptionTests(unittest.TestCase):
    def sample(self, fmt):
        return (ROOT / f"examples/lighthouse.{fmt}").read_text(encoding="utf-8")

    def test_srt_and_vtt_match(self):
        srt, vtt = (parse(self.sample(fmt), fmt) for fmt in ("srt", "vtt"))
        self.assertEqual([(x.start_ms, x.end_ms, x.lines) for x in srt],
                         [(x.start_ms, x.end_ms, x.lines) for x in vtt])
        self.assertEqual(audit(srt)["warnings"], 0)
        self.assertEqual(audit(vtt)["last_end_ms"], 4500)

    def test_timestamp_exact(self):
        self.assertEqual(timestamp("01:02:03,004", "srt"), 3723004)
        self.assertEqual(timestamp("02:03.004", "vtt"), 123004)
        for value in ("00:60:00,000", "x", "00:01:02.003", "00:00:00,0010"):
            with self.assertRaises(ParseError):
                timestamp(value, "srt")

    def test_sequential_srt(self):
        with self.assertRaisesRegex(ParseError, "sequence"):
            parse(self.sample("srt").replace("\n2\n", "\n3\n"), "srt")

    def test_vtt_optional_identifier(self):
        vtt = self.sample("vtt").replace("opening\n", "").replace("closing\n", "")
        self.assertEqual(len(parse(vtt, "vtt")), 2)

    def test_duplicate_vtt_identifier(self):
        with self.assertRaisesRegex(ParseError, "duplicate"):
            parse(self.sample("vtt").replace("closing", "opening"), "vtt")

    def test_no_vtt_header(self):
        with self.assertRaises(ParseError):
            parse("00:00.000 --> 00:02.000\nhello", "vtt")

    def test_reject_vtt_settings_style_and_markup(self):
        original = self.sample("vtt")
        for change in (original.replace("00:02.000", "00:02.000 align:start"),
                       original.replace("opening", "STYLE"),
                       original.replace("quiet", "<b>quiet</b>")):
            with self.assertRaises(ParseError):
                parse(change, "vtt")

    def test_crlf_and_bom(self):
        self.assertEqual(len(parse("\ufeff" + self.sample("srt").replace("\n", "\r\n"), "srt")), 2)

    def test_overlap_with_nested_cue(self):
        cues = [Cue("1", 0, 6000, ("first",)), Cue("2", 1000, 2000, ("second",)),
                Cue("3", 3000, 4000, ("third",))]
        self.assertEqual([f["cue_index"] for f in audit(cues)["findings"] if f["code"] == "OVERLAP"], [2, 3])

    def test_reversed_and_zero_duration(self):
        result = audit([Cue("1", 0, 0, ("zero",)), Cue("2", 200, 100, ("reverse",))])
        self.assertEqual(result["errors"], 2)

    def test_order_error_and_media_end(self):
        result = audit([Cue("1", 2000, 3000, ("one",)), Cue("2", 1000, 3500, ("two",))],
                       media_end_ms=3200)
        self.assertTrue({"ORDER", "OVERLAP", "MEDIA_END"} <= {x["code"] for x in result["findings"]})

    def test_readability_and_trailing_gap(self):
        result = audit([Cue("1", 3000, 3100, ("long text", "another line", "third line"))],
                       media_end_ms=7000, max_line_chars=5)
        self.assertTrue(result["valid"])
        self.assertTrue({"GAP", "TRAILING_GAP", "CPS", "DURATION_RANGE", "LINE_LENGTH",
                         "LINE_COUNT"} <= {x["code"] for x in result["findings"]})

    def test_exact_timing_uses_milliseconds(self):
        result = audit([Cue("1", 0, 500, ("1234567890",))], max_cps=20)
        self.assertEqual(result["max_cps"], 20)
        self.assertEqual(result["warnings"], 0)

    def test_bad_cps_threshold(self):
        for val in (float("nan"), float("inf"), 0):
            with self.assertRaises(ValueError):
                audit([Cue("1", 0, 1000, ("one",))], max_cps=val)

    def test_cli_real_file(self):
        for fmt in ("srt", "vtt"):
            run = subprocess.run([sys.executable, str(ROOT / "caption_audit.py"),
                                  str(ROOT / f"examples/lighthouse.{fmt}")],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0)
            self.assertTrue(json.loads(run.stdout)["valid"])

    def test_cli_overlap_and_parse_error(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.srt"
            p.write_text(self.sample("srt").replace("00:00:02,200", "00:00:01,200"), encoding="utf-8")
            cmd = [sys.executable, str(ROOT / "caption_audit.py"), str(p)]
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 1)
            p.write_text("broken", encoding="utf-8")
            self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)

    def test_cli_strict_warning(self):
        cmd = [sys.executable, str(ROOT / "caption_audit.py"),
               str(ROOT / "examples/lighthouse.srt"), "--max-cps", "1", "--strict"]
        run = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertGreater(json.loads(run.stdout)["warnings"], 0)


if __name__ == "__main__":
    unittest.main()
