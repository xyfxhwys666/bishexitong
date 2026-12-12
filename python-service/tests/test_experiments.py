import unittest
from app.experiments import summarize


class ExperimentTests(unittest.TestCase):
    def test_failed_samples_are_counted_not_zero_filled(self):
        base = dict(group='multi', strategy='cover', privacyLevel='strict')
        rows = [dict(**base, status='COMPLETED', ssim=.2),
                dict(**base, status='FAILED'), dict(**base, status='COMPLETED', ssim=.4)]
        summary = summarize(rows)[0]
        self.assertEqual(summary['attempts'], 3)
        self.assertEqual(summary['failed'], 1)
        self.assertAlmostEqual(summary['ssim_mean'], .3)
        self.assertIsNone(summary['faceRoiSsim_mean'])
