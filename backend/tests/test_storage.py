from contextlib import closing
from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ClientError

from hometech.core.config import Settings
from hometech.storage.s3 import create_s3_client, initialize_bucket


def test_signing_client_uses_browser_endpoint():
    settings = Settings(
        _env_file=None,
        s3_endpoint_url="http://seaweedfs:8333",
        s3_public_endpoint_url="http://localhost:8333",
    )
    with closing(create_s3_client(settings, public=True)) as client:
        url = client.generate_presigned_url(
            "put_object", Params={"Bucket": "manuals", "Key": "example.pdf"}, ExpiresIn=60
        )
    assert url.startswith("http://localhost:8333/manuals/example.pdf?")
    assert "X-Amz-Signature=" in url


@pytest.mark.parametrize("exists", [True, False])
def test_bucket_initialization_is_repeatable(exists):
    client = MagicMock()
    if not exists:
        client.head_bucket.side_effect = ClientError({"Error": {"Code": "404"}}, "HeadBucket")
    with patch("hometech.storage.s3.create_s3_client", return_value=client):
        initialize_bucket(Settings(_env_file=None))
    assert client.create_bucket.call_count == (0 if exists else 1)
    client.close.assert_called_once()
    rule = client.put_bucket_cors.call_args.kwargs["CORSConfiguration"]["CORSRules"][0]
    assert rule["AllowedOrigins"] == ["http://localhost:5173", "http://127.0.0.1:5173"]
    assert "PUT" in rule["AllowedMethods"] and "*" not in rule["AllowedOrigins"]


def test_bucket_permission_errors_are_not_treated_as_missing():
    client = MagicMock()
    client.head_bucket.side_effect = ClientError({"Error": {"Code": "403"}}, "HeadBucket")
    with (
        patch("hometech.storage.s3.create_s3_client", return_value=client),
        pytest.raises(ClientError),
    ):
        initialize_bucket(Settings(_env_file=None))
    client.create_bucket.assert_not_called()
