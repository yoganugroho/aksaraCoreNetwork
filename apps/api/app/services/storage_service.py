"""
Storage service — S3-compatible file storage via boto3.
Works with any S3-compatible store: SeaweedFS (bundled compose), AWS S3, R2, etc.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import BinaryIO

import boto3
from botocore.exceptions import ClientError, NoCredentialsError
from fastapi import HTTPException, status

from app.core.config import settings


class StorageService:
    """
    S3-compatible file storage.

    Keys are chosen by app.files.service.storage_key:
        journals/{journal_id}/{file_id}                       (journal files)
        manuscripts/{owner_id}/{manuscript_id}/{filename}      (personal mode)

    All files are stored in the bucket defined by settings.storage_bucket.
    """

    def __init__(self) -> None:
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.storage_endpoint,
            aws_access_key_id=settings.storage_access_key,
            aws_secret_access_key=settings.storage_secret_key,
            use_ssl=settings.storage_use_ssl,
        )
        self.bucket = settings.storage_bucket

    # -----------------------------------------------------------------------
    # Upload
    # -----------------------------------------------------------------------

    def upload(self, key: str, file_obj: BinaryIO, content_type: str) -> str:
        """Upload a file under `key` and return the key."""
        try:
            self.client.upload_fileobj(
                file_obj,
                self.bucket,
                key,
                ExtraArgs={"ContentType": content_type},
            )
        except NoCredentialsError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "type": "https://aksara.science/errors/storage",
                    "title": "Storage Unavailable",
                    "status": 503,
                    "detail": "File storage credentials are not configured.",
                },
            ) from exc
        except ClientError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "type": "https://aksara.science/errors/storage",
                    "title": "Storage Error",
                    "status": 503,
                    "detail": f"Failed to upload file: {exc}",
                },
            ) from exc
        return key

    # -----------------------------------------------------------------------
    # Download
    # -----------------------------------------------------------------------

    def get_presigned_url(self, key: str, expires_in: int = 3600) -> str:
        """
        Generate a presigned URL for temporary file access.

        Args:
            key: The S3 object key.
            expires_in: URL expiry in seconds (default 1 hour).

        Returns:
            str: A presigned URL for direct download.
        """
        try:
            url = self.client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": key},
                ExpiresIn=expires_in,
            )
        except ClientError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "type": "https://aksara.science/errors/storage",
                    "title": "Storage Error",
                    "status": 503,
                    "detail": f"Failed to generate download URL: {exc}",
                },
            ) from exc
        return url

    def open_object(self, key: str) -> tuple[Iterator[bytes], int | None]:
        """
        Open an object for streaming: (chunk iterator, length). Used by file
        downloads, which go through the API so the response can name the file
        (the bundled SeaweedFS can't sign response-content-disposition).
        """
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "type": "https://aksara.science/errors/storage",
                    "title": "Storage Error",
                    "status": 503,
                    "detail": "The file could not be read from storage.",
                },
            ) from exc
        return response["Body"].iter_chunks(1024 * 1024), response.get("ContentLength")

    def download_to_bytes(self, key: str) -> bytes:
        """
        Download a file and return its raw bytes.
        Used by the AI pipeline worker for PDF text extraction.
        """
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
            return response["Body"].read()
        except ClientError as exc:
            raise RuntimeError(f"Failed to download {key}: {exc}") from exc

    # -----------------------------------------------------------------------
    # Delete
    # -----------------------------------------------------------------------

    def delete_file(self, key: str) -> None:
        """Delete a file from storage. Silently succeeds if not found."""
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except ClientError:
            pass  # Already deleted or doesn't exist
