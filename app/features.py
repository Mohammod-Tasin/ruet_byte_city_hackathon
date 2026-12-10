from typing import Any
from .models import MISSING
from .session import Session


def get_fact(name: str, event: dict, session: Session) -> Any:
    """[teammate B] Value of fact `name` for this event, or MISSING."""
    return MISSING
