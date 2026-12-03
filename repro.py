import logging, sys
logging.basicConfig(stream=sys.stderr, level=logging.WARNING)

from django.db import transaction
from rest_framework.test import APIClient
from src.modules.users.infrastructure.persistence.models import User as U

admin = U.objects.filter(role="PLATFORM_SUPERADMIN", is_active=True).first()
print("acting as: - repro.py:9", admin.email)

client = APIClient(raise_request_exception=False, HTTP_HOST="localhost")
client.force_authenticate(user=admin)

with transaction.atomic():
    r = client.post(
        "/api/platform/companies/4776b747-99b1-4886-ba91-d4867685c9ad/users/",
        {"name": "vidhya", "email": "support@bwsindia.com",
         "password": "Vidhya@1234", "role": "ADMIN"},
        format="json",
    )
    print("STATUS: - repro.py:21", r.status_code)
    print("BODY: - repro.py:22", getattr(r, "data", r.content))
    transaction.set_rollback(True)  # undo, nothing is saved