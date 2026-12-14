"""S3-compatible client setup shared by API checks and local initialization."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hometech.core.limits import HEALTH_TIMEOUT_SECONDS

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from hometech.core.config import Settings


def create_s3_client(settings: Settings, *, public: bool = False) -> S3Client:
    """Construct an S3-compatible client using internal or browser-accessible signing endpoints."""
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_public_endpoint_url if public else settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
        region_name=settings.s3_region,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=HEALTH_TIMEOUT_SECONDS,
            read_timeout=HEALTH_TIMEOUT_SECONDS,
            retries={"max_attempts": 0},
        ),
    )


def initialize_bucket(settings: Settings) -> None:
    """Idempotently create the local bucket and apply the browser upload CORS policy."""
    client = create_s3_client(settings)
    try:
        try:
            client.head_bucket(Bucket=settings.s3_bucket)
        except ClientError as error:
            if error.response["Error"]["Code"] not in {"404", "NoSuchBucket"}:
                raise
            try:
                client.create_bucket(Bucket=settings.s3_bucket)
            except ClientError as create_error:
                if create_error.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
                    raise
        client.put_bucket_cors(
            Bucket=settings.s3_bucket,
            CORSConfiguration={
                "CORSRules": [
                    {
                        "AllowedOrigins": settings.app_origins,
                        "AllowedMethods": ["PUT", "GET", "HEAD"],
                        "AllowedHeaders": ["content-type"],
                        "ExposeHeaders": ["ETag"],
                        "MaxAgeSeconds": 300,
                    }
                ]
            },
        )
    finally:
        client.close()


if __name__ == "__main__":
    initialize_bucket(Settings())
