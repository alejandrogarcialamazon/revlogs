"""Reescritura completa, estados no confiables y administración sin escanear logs."""

import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from revlogs.analyzer import LogAnalyzer
from revlogs.cli import main
from revlogs.incremental import Checkpoints
from revlogs.limits import ScanLimits
from revlogs.matching import Counter
from revlogs.models import Severity
from revlogs.parsers import ParsedLine


class CheckpointHardeningTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.log = self.root / "app.log"
        self.log.write_text("ERROR first\n")
        self.path = self.root / "state.json"

    def scan(self) -> int:
        with Checkpoints(self.path) as state:
            result = LogAnalyzer(checkpoints=state).scan([self.log])
            self.assertFalse(result.operational_failed)
            state.save()
            return result.total(Severity.ERROR)

    def cli(self, *arguments: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = main(["--state", str(self.path), *arguments])
        return code, output.getvalue()

    def test_rewrite_in_middle_preserving_size_prefix_and_tail(self) -> None:
        self.log.write_text("INFO padding\n" * 1500 + "ERROR end\n")
        self.assertEqual(self.scan(), 1)
        data = bytearray(self.log.read_bytes())
        prefix, tail, size = data[:4096], data[-4096:], len(data)
        data[6000:6007] = b" ERROR "
        self.log.write_bytes(data)
        self.assertEqual(self.log.stat().st_size, size)
        self.assertEqual(data[:4096], prefix)
        self.assertEqual(data[-4096:], tail)
        self.assertEqual(self.scan(), 2)
        self.assertEqual(self.scan(), 0)

    def test_rewrite_while_parsing_does_not_checkpoint(self) -> None:
        with Checkpoints(self.path) as state:
            analyzer = LogAnalyzer(checkpoints=state)
            original = analyzer.parser.parse

            def mutate(line: str, counter: Counter) -> ParsedLine:
                self.log.write_text("ERROR other\n")
                return original(line, counter)

            with patch.object(analyzer.parser, "parse", side_effect=mutate):
                result = analyzer.scan([self.log])
            self.assertTrue(result.operational_failed)
            self.assertFalse(result.files[0].complete)
            self.assertEqual(result.issues[0].code, "checkpoint_changed")
            self.assertEqual(state.entries, {})

    def test_verification_respects_total_budget_and_does_not_advance(self) -> None:
        self.scan()
        before = self.path.read_bytes()
        with Checkpoints(self.path) as state:
            result = LogAnalyzer(
                checkpoints=state, limits=ScanLimits(max_total_bytes=5)
            ).scan([self.log])
            self.assertTrue(result.operational_failed)
            self.assertEqual(result.issues[0].code, "resource_limit")
        self.assertEqual(self.path.read_bytes(), before)

    def test_complete_digest_and_no_log_content(self) -> None:
        self.scan()
        raw = json.loads(self.path.read_bytes())
        self.assertEqual(raw["version"], 2)
        entry = raw["files"][str(self.log)]
        self.assertEqual(
            entry["digest"], hashlib.sha256(self.log.read_bytes()).hexdigest()
        )
        self.assertNotIn("ERROR", self.path.read_text())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_malformed_entries_rejected_at_load(self) -> None:
        self.scan()
        original = json.loads(self.path.read_bytes())
        mutations = [
            ("offset", True),
            ("offset", -1),
            ("offset", "12"),
            ("lines", 999),
            ("lines", 0),
            ("digest", "invalid"),
            ("identity", [True, 2]),
            ("identity", [1]),
            ("extra", 1),
        ]
        for key, value in mutations:
            raw = json.loads(json.dumps(original))
            raw["files"][str(self.log)][key] = value
            self.path.write_text(json.dumps(raw))
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                with Checkpoints(self.path):
                    pass
        # A failed load must release its lock.
        self.path.write_text(json.dumps(original))
        with Checkpoints(self.path):
            pass

    def test_invalid_roots_and_duplicate_keys_rejected(self) -> None:
        for text in [
            "[]",
            "null",
            '{"version":2,"version":2,"signature":null,"files":{}}',
            '{"version":true,"signature":null,"files":{}}',
            '{"version":2,"signature":null,"files":{"/tmp/a":{}}}',
        ]:
            self.path.write_text(text)
            with self.subTest(text=text), self.assertRaises(ValueError):
                with Checkpoints(self.path):
                    pass

    def test_symlinks_fifo_hardlinks_and_parent_symlink_rejected(self) -> None:
        target = self.root / "target"
        target.write_text("{}")
        self.path.symlink_to(target)
        with self.assertRaises(OSError):
            with Checkpoints(self.path):
                pass
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaises(ValueError):
            with Checkpoints(self.path):
                pass
        self.path.unlink()
        os.link(target, self.path)
        with self.assertRaises(ValueError):
            with Checkpoints(self.path):
                pass
        folder = self.root / "linked"
        folder.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            with Checkpoints(folder / "other.json"):
                pass

    def test_lock_symlink_rejected_without_touching_target(self) -> None:
        target = self.root / "target"
        target.write_text("unchanged")
        self.path.with_name(self.path.name + ".lock").symlink_to(target)
        with self.assertRaises(OSError):
            with Checkpoints(self.path):
                pass
        self.assertEqual(target.read_text(), "unchanged")

    def test_failed_replace_preserves_state_and_cleans_temporary(self) -> None:
        self.scan()
        before = self.path.read_bytes()
        with Checkpoints(self.path) as state:
            with patch(
                "revlogs.incremental.os.replace",
                side_effect=OSError("synthetic failure"),
            ):
                with self.assertRaises(OSError):
                    state.save()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.root.glob(".revlogs-state-*")), [])

    def test_outside_replacement_not_overwritten(self) -> None:
        self.scan()
        with Checkpoints(self.path) as state:
            replacement = self.root / "replacement"
            replacement.write_text("external")
            replacement.replace(self.path)
            with self.assertRaises(ValueError):
                state.save()
        self.assertEqual(self.path.read_text(), "external")

    def test_failed_report_does_not_advance_checkpoint(self) -> None:
        self.scan()
        before = self.path.read_bytes()
        with self.log.open("a") as stream:
            stream.write("ERROR next\n")
        with patch(
            "revlogs.cli.write_report", side_effect=OSError("synthetic failure")
        ):
            self.assertEqual(
                self.cli(str(self.log), "-o", str(self.root / "out.md"))[0], 2
            )
        self.assertEqual(self.path.read_bytes(), before)

    def test_state_show_reset_and_prune_without_scan(self) -> None:
        self.scan()
        before = self.path.read_bytes()
        with patch(
            "revlogs.cli.LogAnalyzer.scan", side_effect=AssertionError("must not scan")
        ):
            code, output = self.cli("--state-action", "show")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(output)["file_count"], 1)
            self.assertEqual(self.path.read_bytes(), before)
            self.log.unlink()
            self.assertEqual(self.cli("--state-action", "prune")[0], 0)
            self.assertEqual(json.loads(self.path.read_bytes())["files"], {})
            self.path.write_text("broken state")
            self.assertEqual(self.cli("--state-action", "reset")[0], 0)
            self.assertEqual(
                json.loads(self.path.read_bytes()),
                {"version": 2, "signature": None, "files": {}},
            )

    def test_legacy_requires_explicit_reset(self) -> None:
        self.scan()
        raw = json.loads(self.path.read_bytes())
        raw["version"] = 1
        for entry in raw["files"].values():
            entry["prefix"] = entry.pop("digest")
        self.path.write_text(json.dumps(raw))
        with Checkpoints(self.path) as state:
            self.assertEqual(state.inspect()["version"], 1)
            with self.assertRaisesRegex(ValueError, "reset"):
                LogAnalyzer(checkpoints=state).scan([self.log])
        self.assertEqual(self.cli("--state-action", "reset")[0], 0)
        self.assertEqual(self.scan(), 1)

    def test_changed_rules_require_reset(self) -> None:
        self.scan()
        with Checkpoints(self.path) as state:
            with self.assertRaisesRegex(ValueError, "reglas"):
                LogAnalyzer(checkpoints=state, redact=True).scan([self.log])

    def test_missing_state_show_does_not_create_checkpoint(self) -> None:
        self.assertEqual(self.cli("--state-action", "show")[0], 2)
        self.assertFalse(self.path.exists())

    def test_reuse_context_and_reject_nested_entry(self) -> None:
        self.scan()
        state = Checkpoints(self.path)
        with state:
            with self.assertRaises(ValueError):
                with state:
                    pass
            self.assertEqual(len(state.entries), 1)
        self.assertEqual(self.cli("--state-action", "reset")[0], 0)
        with state:
            self.assertEqual(state.entries, {})
            self.assertIsNone(state.signature)

    def test_path_reader_forwards_incremental_options(self) -> None:
        from revlogs.reader import read_lines

        self.log.write_bytes(b"INFO old\nERROR next\nWARNING pending")
        blocks: list[bytes] = []
        lines = list(
            read_lines(
                self.log,
                offset=9,
                start_line=1,
                complete_lines_only=True,
                on_raw_line=blocks.append,
            )
        )
        self.assertEqual(lines, [(2, "ERROR next", False)])
        self.assertEqual(blocks, [b"ERROR next\n"])

    def test_unsigned_64_bit_inode_is_valid_but_larger_identity_is_rejected(
        self,
    ) -> None:
        self.scan()
        raw = json.loads(self.path.read_bytes())
        raw["files"][str(self.log)]["identity"][1] = 2**63 + 1
        self.path.write_text(json.dumps(raw))
        with Checkpoints(self.path) as state:
            self.assertEqual(state.entries[str(self.log)]["identity"][1], 2**63 + 1)
        raw["files"][str(self.log)]["identity"][1] = 2**64
        self.path.write_text(json.dumps(raw))
        with self.assertRaises(ValueError):
            with Checkpoints(self.path):
                pass

    def test_unterminated_lines_still_consume_budget_and_obey_limits(self) -> None:
        self.log.write_bytes(b"ERROR pending")
        for limits in [
            ScanLimits(max_line_bytes=3),
            ScanLimits(max_total_bytes=3),
            ScanLimits(max_file_bytes=3),
        ]:
            with self.subTest(limits=limits), Checkpoints(self.path) as state:
                result = LogAnalyzer(checkpoints=state, limits=limits).scan([self.log])
                self.assertTrue(result.operational_failed)
                self.assertEqual(result.issues[0].code, "resource_limit")
                self.assertEqual(state.entries, {})
        with Checkpoints(self.path) as state:
            result = LogAnalyzer(checkpoints=state).scan([self.log])
            self.assertFalse(result.operational_failed)
            self.assertEqual(result.total(Severity.ERROR), 0)
            self.assertEqual(result.bytes_read, len(b"ERROR pending"))
            self.assertEqual(state.entries[str(self.log)]["offset"], 0)
