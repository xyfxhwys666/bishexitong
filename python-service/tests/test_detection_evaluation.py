import unittest
from app.detection_evaluation import evaluate, match_boxes


class EvaluationTests(unittest.TestCase):
    def test_duplicate_prediction_is_false_positive(self):
        box = dict(x=0, y=0, width=10, height=10)
        self.assertEqual(match_boxes([box, box], [box]), dict(tp=1, fp=1, fn=0))

    def test_missing_annotation_is_skipped(self):
        rows, summary = evaluate([dict(id='a', boxes=[]), dict(id='b', boxes=[])], {'a': []}, .5)
        self.assertEqual(summary['annotatedImages'], 1)
        self.assertEqual(summary['skippedImages'], 1)
        self.assertIsNone(summary['recall'])

    def test_augmenting_match_avoids_greedy_undercount(self):
        a = dict(x=0, y=0, width=10, height=10)
        b = dict(x=5, y=0, width=10, height=10)
        broad = dict(x=0, y=0, width=15, height=10)
        self.assertEqual(match_boxes([broad, a], [a, b], .5)['tp'], 2)
