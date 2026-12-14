"""Registration requires explicit, nonblank name components."""

import pytest
from pydantic import ValidationError

from hometech.models.auth import Registration


def test_registration_trims_names():
    registration = Registration(
        first_name="  Alice Mary  ",
        last_name="  Smith Jones  ",
        email="alice@example.com",
        password="a sufficiently long password",
    )
    assert registration.first_name == "Alice Mary"
    assert registration.last_name == "Smith Jones"


@pytest.mark.parametrize("field", ["first_name", "last_name"])
@pytest.mark.parametrize("value", ["", "   ", None])
def test_registration_rejects_missing_or_blank_names(field, value):
    data = {
        "first_name": "Alice",
        "last_name": "Smith",
        "email": "alice@example.com",
        "password": "a sufficiently long password",
    }
    if value is None:
        del data[field]
    else:
        data[field] = value
    with pytest.raises(ValidationError):
        Registration(**data)
