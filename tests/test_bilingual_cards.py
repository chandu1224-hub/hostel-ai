"""Bilingual configuration and local card smoke tests (no network or live DB)."""
import os
import unittest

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
        self.assertEqual(set(i18n.T), {"en", "ta"})
        self.assertEqual(set(i18n.LANG_NAMES), {"en", "ta"})

    def test_voice_normalization_excludes_hindi_urdu(self):
        self.assertEqual(voice._normalise_lang("Tamil"), "ta")
        self.assertEqual(voice._normalise_lang("English"), "en")
        self.assertEqual(voice._normalise_lang("Hindi"), "en")
        self.assertEqual(voice._normalise_lang("Urdu"), "en")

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
