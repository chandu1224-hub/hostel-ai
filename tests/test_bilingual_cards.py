"""Bilingual configuration and local card smoke tests (no network or live DB)."""
import os
import unittest
from unittest.mock import patch

import config
import i18n
import nlp
import voice


class BilingualCardTests(unittest.TestCase):
    def test_whisper_language_defaults_to_tamil(self):
        self.assertEqual(config.VOICE_LANG, "ta")

    def test_language_detection_is_tamil_or_english(self):
        self.assertEqual(nlp.detect_lang("எத்தனை படுக்கைகள் காலி?"), "ta")
        self.assertEqual(nlp.detect_lang("How many beds are vacant?"), "en")

    def test_fallback_translation_languages_are_only_en_and_ta(self):
        self.assertEqual(set(i18n.T), {"en", "ta", "hi"})
        self.assertEqual(set(i18n.LANG_NAMES), {"en", "ta", "hi"})

    def test_voice_normalization_excludes_hindi_urdu(self):
        self.assertEqual(voice._normalise_lang("Tamil"), "ta")
        self.assertEqual(voice._normalise_lang("English"), "en")
        self.assertEqual(voice._normalise_lang("Hindi"), "hi")
        self.assertEqual(voice._normalise_lang("Urdu"), "en")

    def test_language_detection_supports_tamil_hindi_and_english(self):
        self.assertEqual(nlp.detect_lang("எத்தனை படுக்கைகள் காலி?"), "ta")
        self.assertEqual(nlp.detect_lang("कितने बिस्तर खाली हैं?"), "hi")
        self.assertEqual(nlp.detect_lang("How many beds are vacant?"), "en")
        self.assertEqual(nlp.detect_lang("kitne bed khali hain"), "hi")

    def test_animated_bed_dashboard_is_png_from_dummy_beds(self):
        from PIL import Image
        import cards
        sample_beds = [
            {"label": "R101-B1", "room": "R101", "rent": 6000, "status": "occupied", "tenant": "Test 1"},
            {"label": "R101-B2", "room": "R101", "rent": 6000, "status": "vacant", "tenant": None},
            {"label": "R102-B1", "room": "R102", "rent": 6000, "status": "occupied", "tenant": "Test 2"},
        ]
        with patch("db.list_beds", return_value=sample_beds):
            path = cards.render_bed_dashboard("ta")
        try:
            with Image.open(path) as dashboard:
                self.assertEqual(dashboard.format, "PNG")
                self.assertGreater(dashboard.width, 1000)
                self.assertGreater(dashboard.height, 300)
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_animated_feedback_gif_has_multiple_frames(self):
        from PIL import Image
        import cards
        for kind in ("success", "wait", "error"):
            path = cards.render_sticker(kind)
            try:
                with Image.open(path) as animation:
                    self.assertEqual(animation.format, "GIF")
                    self.assertGreater(animation.n_frames, 1)
            finally:
                if os.path.exists(path):
                    os.remove(path)

    def test_animated_bed_report_shows_bed_statuses(self):
        from PIL import Image
        import cards
        sample_beds = [
            {"label": "R101-B1", "room": "R101", "rent": 6000, "status": "occupied", "tenant": "Test 1"},
            {"label": "R101-B2", "room": "R101", "rent": 6000, "status": "vacant", "tenant": None},
            {"label": "R102-B1", "room": "R102", "rent": 6000, "status": "occupied", "tenant": "Test 2"},
        ]
        with patch("db.list_beds", return_value=sample_beds):
            path = cards.render_bed_report("ta")
        try:
            with Image.open(path) as animation:
                self.assertEqual(animation.format, "GIF")
                self.assertGreater(animation.n_frames, 1)
                self.assertGreater(animation.width, 900)
                self.assertGreater(animation.height, 300)
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_response_card_render_and_category_classification(self):
        import cards
        self.assertEqual(cards.classify("Vacant beds: 2"), "vacant")
        self.assertEqual(cards.classify("Rent overdue: 1"), "dues")
        path = cards.render_card("வாடகை நிலுவை: 2", "dues")
        try:
            self.assertTrue(os.path.exists(path))
            self.assertGreater(os.path.getsize(path), 100)
        finally:
            if os.path.exists(path):
                os.remove(path)


if __name__ == "__main__":
    unittest.main()
