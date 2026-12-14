"""Validation policy shared by application inputs."""

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    """Reject unknown input fields rather than silently dropping caller mistakes."""

    model_config = ConfigDict(extra="forbid")
