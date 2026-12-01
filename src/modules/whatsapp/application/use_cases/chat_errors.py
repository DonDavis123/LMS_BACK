from src.modules.whatsapp.application.use_cases._common import ConflictError

CHAT_NOT_FOUND = "Chat not found."
BATCH_NOT_FOUND = "Batch not found."

CODE_CLIENT_EXISTS = "CLIENT_EXISTS"
CODE_LEAD_EXISTS = "LEAD_EXISTS"
CODE_COUNT_CHANGED = "COUNT_CHANGED"


class InboxConflict(ConflictError):
    """A 409 that also carries a machine-readable ``code`` and extra fields."""

    code = ""

    def payload(self) -> dict:
        return {"code": self.code}


class ChatConflict(InboxConflict):
    """The number already belongs to a lead (LEAD_EXISTS) or to a contact or
    account (CLIENT_EXISTS)."""

    def __init__(self, message: str, code: str, matched_record: dict):
        super().__init__(message)
        self.code = code
        self.matched_record = matched_record

    def payload(self) -> dict:
        return {"code": self.code, "matched_record": self.matched_record}


class CountChanged(InboxConflict):
    code = CODE_COUNT_CHANGED

    def __init__(self, actionable: int):
        super().__init__("The number of chats changed. Review the preview again.")
        self.actionable = actionable

    def payload(self) -> dict:
        return {"code": self.code, "actionable": self.actionable}
