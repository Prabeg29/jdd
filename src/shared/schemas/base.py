"""Shared base for Pydantic models of files and stored documents."""

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    """Rejects unknown keys and is immutable once parsed."""

    # Inputs can be personal data, and Lambda logs the message of an uncaught error.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
