import unittest

from scripts.check_traceability import ids


class RequirementIdBoundaryTests(unittest.TestCase):
    def test_does_not_read_functional_requirement_inside_nfr(self):
        self.assertEqual(ids("НФТ-6", "ФТ"), set())

    def test_does_not_read_story_inside_other_identifier(self):
        self.assertEqual(ids("СИ-1", "И"), set())

    def test_preserves_own_ids_and_ranges(self):
        self.assertEqual(ids("ФТ-5–ФТ-6, ФТ-8", "ФТ"), {5, 6, 8})
        self.assertEqual(ids("И-1, И-3–И-4", "И"), {1, 3, 4})


if __name__ == "__main__":
    unittest.main()
