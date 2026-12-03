from django.test import SimpleTestCase, override_settings

from src.modules.shared.presentation.password_validation import password_errors

# The test settings only enable the length validator, so switch on the real
# similarity validator exactly as config/settings.py configures it.
SIMILARITY = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("email", "name")},
    },
]


@override_settings(AUTH_PASSWORD_VALIDATORS=SIMILARITY)
class PasswordSimilarityTests(SimpleTestCase):

    def test_password_similar_to_name_is_a_validation_error_not_a_crash(self):
        errors = password_errors(
            "Vidhya@1234", email="support@bwsindia.com", name="vidhya"
        )
        self.assertEqual(len(errors), 1)
        self.assertIn("too similar", errors[0])

    def test_password_similar_to_email_is_a_validation_error_not_a_crash(self):
        errors = password_errors(
            "support@bwsindia1", email="support@bwsindia.com", name="Someone"
        )
        self.assertEqual(len(errors), 1)

    def test_unrelated_password_passes(self):
        self.assertEqual(
            password_errors("Zx9!kLmQ#42pw", email="a@b.com", name="vidhya"), []
        )
