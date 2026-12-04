from django.test import SimpleTestCase

from src.modules.shared.infrastructure.persistence.phone_search import (
    phone_search_digits,
)


class PhoneSearchDigitsTests(SimpleTestCase):
    def test_phone_like_searches_return_digits(self):
        self.assertEqual(phone_search_digits("98765 43210"), "9876543210")
        self.assertEqual(phone_search_digits("+91 98765-43210"), "919876543210")
        self.assertEqual(phone_search_digits("(022) 2345"), "0222345")

    def test_text_or_short_searches_are_not_phone_searches(self):
        self.assertIsNone(phone_search_digits("john"))
        self.assertIsNone(phone_search_digits("acme 123456"))
        self.assertIsNone(phone_search_digits("12"))
        self.assertIsNone(phone_search_digits(None))
        self.assertIsNone(phone_search_digits(""))
