from django.urls import path

from .views.task_detail import TaskDetailView
from .views.task_bulk_verify import TaskBulkVerifyView
from .views.task_list import TaskListView
from .views.task_reopen import TaskReopenView
from .views.task_verify import TaskVerifyView


urlpatterns = [
    path("", TaskListView.as_view(), name="tasks"),
    path("bulk-verify/", TaskBulkVerifyView.as_view(), name="task-bulk-verify"),
    path("<uuid:task_id>/", TaskDetailView.as_view(), name="task-detail"),
    path("<uuid:task_id>/verify/", TaskVerifyView.as_view(), name="task-verify"),
    path("<uuid:task_id>/reopen/", TaskReopenView.as_view(), name="task-reopen"),
]
