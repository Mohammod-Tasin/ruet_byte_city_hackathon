from .models import ACK
from .session import Session


def process(session: Session, event: dict) -> tuple[int, dict]:
    """[teammate C] All types except SESSION_START and RULES_UPDATE."""
    return 200, dict(ACK)
