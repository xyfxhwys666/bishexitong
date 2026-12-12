"""Run with: python -m unittest discover -s tests"""
import unittest
from unittest.mock import patch

import numpy as np

from app.image_pipeline import FaceRegion, apply_strategy, detect_faces, merge_face_regions


class DetectionTests(unittest.TestCase):
    def test_tile_search_continues_after_foreground_detection(self):
        calls = []

        def detector(image):
            calls.append(image.shape)
            if image.shape[0] < 200 and image.shape[1] < 200:
                return [FaceRegion(image.shape[1]//4, image.shape[0]//4,
                                   image.shape[1]//2, image.shape[0]//2, .9)]
            if len(calls) == 1:
                return [FaceRegion(20, 20, 60, 60, .95)]
            if len(calls) == 3:
                return [FaceRegion(150, 100, 20, 20, .9)]
            return []

        with patch('app.image_pipeline._detect_faces_once', side_effect=detector):
            faces = detect_faces(np.zeros((400, 600, 3), np.uint8))
        self.assertGreater(len(calls), 2)
        self.assertEqual(len(faces), 2)

    def test_duplicate_boxes_are_merged(self):
        faces = [FaceRegion(10, 10, 50, 50, .9), FaceRegion(12, 11, 50, 50, .8)]
        self.assertEqual(len(merge_face_regions(faces)), 1)

    def test_all_faces_are_covered_and_background_preserved(self):
        image = np.full((100, 200, 3), 255, np.uint8)
        faces = [FaceRegion(10, 10, 20, 20, .9), FaceRegion(140, 40, 20, 20, .9)]
        output = apply_strategy(image, faces, 'cover', 'strict')
        self.assertTrue(np.all(output[20, 20] == 32))
        self.assertTrue(np.all(output[50, 150] == 32))
        self.assertTrue(np.all(output[90, 100] == 255))


if __name__ == '__main__':
    unittest.main()
