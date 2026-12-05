import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import F

BACKFILL_BATCH_SIZE = 1000


def backfill_completed_tasks_as_verified(apps, schema_editor):
    """Treat every task that is already Completed as verified (closed).

    Admins start with an empty "awaiting verification" queue. completed_at and
    verified_at both take the task's last update time; verified_by stays NULL
    (nobody verified it). ``QuerySet.update()`` is used on purpose: it does not
    run ``auto_now`` (updated_at is left untouched) and sends no signals.
    """
    Task = apps.get_model("tasks", "DjangoTaskModel")
    db = schema_editor.connection.alias
    pending = Task.objects.using(db).filter(
        status="Completed",
        verified_at__isnull=True,
    )

    while True:
        batch_ids = list(
            pending.order_by("pk").values_list("pk", flat=True)[:BACKFILL_BATCH_SIZE]
        )
        if not batch_ids:
            break
        Task.objects.using(db).filter(pk__in=batch_ids).update(
            completed_at=F("updated_at"),
            verified_at=F("updated_at"),
        )


class Migration(migrations.Migration):

    dependencies = [
        ("tasks", "0006_task_assigned_index"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="djangotaskmodel",
            name="completed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="djangotaskmodel",
            name="completed_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="completed_tasks",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="djangotaskmodel",
            name="verified_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="djangotaskmodel",
            name="verified_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="verified_tasks",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="djangotaskmodel",
            name="verification_note",
            field=models.TextField(blank=True, null=True),
        ),
        migrations.AddIndex(
            model_name="djangotaskmodel",
            index=models.Index(
                fields=["company", "is_deleted", "status", "verified_at"],
                name="tasks_co_status_verif_idx",
            ),
        ),
        migrations.AddIndex(
            model_name="djangotaskmodel",
            index=models.Index(
                fields=["company", "is_deleted", "completed_at"],
                name="tasks_co_completed_idx",
            ),
        ),
        # Data step last: no schema change may follow it in the same
        # transaction (PostgreSQL "pending trigger events").
        migrations.RunPython(
            backfill_completed_tasks_as_verified,
            migrations.RunPython.noop,
        ),
    ]
