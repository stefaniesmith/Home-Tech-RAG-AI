"""Load packaged instructions with explicit, validated substitutions."""

import re
from importlib.resources import files
from uuid import UUID

from hometech.agent.replies import ReplyKind


def render_prompt(template: str, device_id: UUID | None) -> str:
    """Require every named slot and leave ordinary literal braces untouched."""
    values = {kind.name: kind.value for kind in ReplyKind}
    values["DEVICE_CONTEXT"] = (
        f"Selected device ID: {device_id}." if device_id else "No device is selected."
    )
    slots = set(re.findall(r"{{([A-Z_]+)}}", template))
    if slots != values.keys():
        raise ValueError("System prompt placeholders do not match required substitutions")
    for name, value in values.items():
        template = template.replace("{{" + name + "}}", value)
    if "{{" in template or "}}" in template:
        raise ValueError("Unresolved system prompt placeholder")
    return template.strip()


def load_system_prompt(device_id: UUID | None = None) -> str:
    """Read the UTF-8 resource from source or an installed distribution."""
    template = files("hometech.agent.prompts").joinpath("system.md").read_text(encoding="utf-8")
    return render_prompt(template, device_id)
