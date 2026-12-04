"""Signals sent by the timeline module.

Other modules (e.g. leads) listen to these, so the timeline never has to
import from them.
"""

from django.dispatch import Signal

# Sent after a timeline event and its targets are stored.
# Keyword arguments: event_type, company_id, targets (list of (type, id)).
timeline_event_recorded = Signal()
