import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

import pikepdf
from PIL import Image

from pdf_compression import Copy, Proposal, analyze, batches, compress_pdfs, target_bytes, total


class CompressTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))

    def test_budget_and_whole_file_groups(self):
        self.assertEqual(target_bytes("15"), 15_000_000)
        self.assertEqual(target_bytes("0,25"), 250_000)
        for text in ("0", "nan", "-1", "x", "inf"):
            with self.assertRaises(ValueError):
                target_bytes(text)
        files = [Copy(Path(str(i)), size, "Original") for i, size in enumerate([8, 9, 6, 7])]
        groups = batches(files, 15)
        self.assertEqual(len(groups), 2)
        self.assertEqual(sorted(i for group in groups for i in group), list(range(4)))
        for group in groups:
            self.assertLessEqual(total(files[i] for i in group), 15)

    def test_target_is_optional_and_individual_files_have_separate_budgets(self):
        self.assertIsNone(target_bytes("  "))
        paths = []
        for i, size in enumerate(((620, 900), (620, 900), (1300, 1700))):
            path = self.home / f"{i}.pdf"
            with Image.effect_noise(size, 40) as scan:
                scan.save(path, quality=98)
            paths.append(path)

        def run(limit, per_file):
            folder = Path(self.enterContext(TemporaryDirectory()))
            return analyze(paths, folder, limit, True, lambda _: None, Event(), per_file=per_file)

        plain = run(None, True)
        self.assertFalse(plain.can_batch())
        self.assertIsNone(plain.smaller)
        self.assertLess(total(plain.balanced), total(plain.sources))
        limit = max(p.stat().st_size for p in paths[:2])
        individual = run(limit, True)
        self.assertEqual(individual.balanced[:2], individual.sources[:2])
        self.assertLess(individual.balanced[2].size, individual.sources[2].size)
        self.assertFalse(individual.can_batch())
        self.assertTrue(individual.within_limit(individual.smaller or individual.balanced))
        self.assertGreater(total(individual.smaller or individual.balanced), limit)
        combined = run(limit, False)
        self.assertFalse(combined.within_limit(combined.sources))
        self.assertLess(combined.balanced[0].size, combined.sources[0].size)

    def test_compare_and_save_both_ways(self):
        files = []
        for j in range(2):
            folder = self.home / str(j)
            folder.mkdir()
            path = folder / "scan.pdf"
            with Image.effect_noise((900, 1250), 40) as scan:
                scan.save(path, quality=98)
            files.append(path)
        originals = [hashlib.sha256(f.read_bytes()).digest() for f in files]

        def run(limit, choice, compare):
            def progress(event):
                if isinstance(event, Proposal):
                    self.plan = event
                    event.reply.put(choice)
            return compress_pdfs(files, self.home, limit, compare, Event(), progress)

        self.assertTrue(run(1000, None, False).cancelled)
        self.assertIsNone(self.plan.smaller)
        self.assertEqual(set(self.home.iterdir()), {f.parent for f in files})
        budget = max(item.size for item in self.plan.balanced) + 100
        grouped = run(budget, "batches", True)
        self.assertEqual(grouped.files_written, 2)
        self.assertEqual(len(list(grouped.folder.glob("Batch *"))), 2)
        for folder in grouped.folder.iterdir():
            self.assertLessEqual(sum(f.stat().st_size for f in folder.iterdir()), budget)
        compact = run(budget, "smaller", True)
        outputs = list(compact.folder.glob("*.pdf"))
        self.assertEqual(len(outputs), 2)
        self.assertEqual(sum(f.stat().st_size for f in outputs), total(self.plan.smaller))
        for output in outputs:
            with pikepdf.open(output) as pdf:
                self.assertEqual(len(pdf.pages), 1)
        self.assertEqual([hashlib.sha256(f.read_bytes()).digest() for f in files], originals)

    def test_oversized_pdf_cannot_be_hidden_in_a_batch(self):
        big = Copy(Path("wide.pdf"), 5_000_001, "Original")
        small = Copy(Path("small.pdf"), 100_000, "Original")
        copies = [big, small]
        plan = Proposal(copies, 5_000_000, copies)
        self.assertFalse(plan.can_batch())
        self.assertFalse(plan.within_limit(copies))

    def test_cancel_before_analysis(self):
        stop = Event()
        stop.set()
        file = self.home / "sample.pdf"
        file.write_bytes(b"synthetic" * 1000)
        result = compress_pdfs([file], self.home, 1000, True, stop, self.fail)
        self.assertTrue(result.cancelled)
        self.assertEqual(list(self.home.iterdir()), [file])
