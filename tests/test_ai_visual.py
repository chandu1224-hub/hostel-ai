"""Tests for optional companion image prompt handling."""
import unittest
from unittest.mock import patch
import ai_visual

class AIVisualTests(unittest.TestCase):
    def test_prompt_scrubs_common_private_identifiers_but_preserves_answer_facts(self):
        prompt = ai_visual._safe_prompt("Contact test@example.com or call +91 98765 43210. Rent ₹6,000")
        self.assertNotIn("test@example.com", prompt)
        self.assertNotIn("98765", prompt)
        # Monetary facts are relevant to faithful answer-grounded visuals and must remain.
        self.assertIn("₹6,000", prompt)
        self.assertIn("[private email]", prompt)
        self.assertIn("[private phone]", prompt)

    def test_disabled_without_cloudflare_credentials(self):
        with patch.object(ai_visual.config, "CLOUDFLARE_ACCOUNT_ID", ""), patch.object(ai_visual.config, "CLOUDFLARE_API_TOKEN", ""):
            import asyncio
            self.assertIsNone(asyncio.run(ai_visual.generate("Example response")))

if __name__ == "__main__":
    unittest.main()
