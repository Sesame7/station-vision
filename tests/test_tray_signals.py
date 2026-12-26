"""Adversarial but deterministic fixtures for weak or misleading signals."""

import unittest

import numpy as np

from detect.tray import TrayDetector
from detect.tray_signals import band_span, stem_center, white_transition
from station.samples import EXAMPLE, sample_image
from station.tuning import parse_draft


class TestMeasurements(unittest.TestCase):
    def test_stem_rank_includes_first_nonempty_row_and_preserves_mask(self):
        mask = np.zeros((9, 7), np.uint8)
        mask[2, 1:4] = 255
        mask[6, 2] = 255
        before = mask.copy()
        self.assertEqual(stem_center(mask, 4, 0), (2, 2, 2))
        self.assertEqual(stem_center(mask, 4, 70), (2, 2, 2))
        self.assertEqual(stem_center(mask, 4, 100), (2, 3, 6))
        self.assertIsNone(stem_center(mask, 5, 100))
        np.testing.assert_array_equal(mask, before)

    def test_reversed_and_flat_are_not_positive_transitions(self):
        mask = np.zeros((30, 20), np.uint8)
        mask[10:] = 255
        self.assertEqual(white_transition(mask, 4, 4, 1), (10, 1))
        self.assertLess(white_transition(mask[::-1], 4, 4, 1)[1], 0)
        self.assertIsNone(white_transition(mask[:7], 4, 4, 1))
        mask.fill(255)
        self.assertEqual(white_transition(mask, 4, 4, 5)[1], 0)

    def test_flat_region_yields_no_height_and_cannot_shift_the_row_reference(self):
        frame = sample_image("ok")
        # Remove the white response on the two strips, keeping the stem.
        frame[25:215, 27:78] = 10
        frame[25:215, 101:151] = 10
        result = TrayDetector(parse_draft(EXAMPLE.read_bytes())).inspect(frame)
        self.assertEqual(result.message, "NG: JUNCTION_LINE_NOT_FOUND_NG r=0 c=0")
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(result.readings[0].contrast, 0)
        self.assertIsNone(result.readings[0].height_delta_px)
        self.assertEqual(result.readings[1].height_delta_px, 0)

    def test_hue_filter_rejects_a_single_colored_speck_per_column(self):
        hsv = np.full((11, 32, 3), (90, 180, 250), dtype=np.uint8)
        hsv[3, 3:17, 0] = 172
        self.assertIsNone(band_span(hsv, 170, 8, 40, 1))
        hsv[:6, 3:17, 0] = 172
        self.assertEqual(band_span(hsv, 170, 8, 40, 1), (3, 16))
        self.assertIsNone(band_span(hsv, 10, 40, 5, 3))
        self.assertEqual(band_span(hsv, 0, 179, 40, 1), (0, 31))

    def test_measured_width_distinguishes_missing_and_out_of_range(self):
        params = parse_draft(EXAMPLE.read_bytes())
        missing = TrayDetector(params).inspect(sample_image("no-band"))
        self.assertEqual(missing.readings[5].band_width_px, 0)
        params["color_band"]["width_check_px"]["max"] = 12
        wide = TrayDetector(params).inspect(sample_image("ok"))
        self.assertEqual(wide.code, missing.code)
        self.assertEqual(wide.readings[0].band_width_px, 17)
        self.assertIsNone(wide.readings[0].offset_px)

    def test_line_contrast_is_configurable_and_checked_before_alignment(self):
        params = parse_draft(EXAMPLE.read_bytes())
        params["junction_line"]["split"]["min_contrast"] = 0.9
        result = TrayDetector(params).inspect(sample_image("offset"))
        self.assertEqual(result.code, "JUNCTION_LINE_NOT_FOUND_NG")
        self.assertIsNone(result.readings[3].offset_px)
        params["junction_line"]["split"]["min_contrast"] = 1.5
        with self.assertRaisesRegex(ValueError, "min_contrast"):
            TrayDetector(params)
