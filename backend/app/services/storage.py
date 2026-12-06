"""Storage abstraction for document uploads."""

import hashlib
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from app.core.config import get_settings

# Type alias for boto3 S3 client - using string annotation to avoid import issues
S3Client = Any


class StorageDriver(Protocol):
    """Protocol for storage drivers."""

    async def generate_presigned_upload_url(
        self,
        storage_key: str,
        content_type: str,
        expires_in_seconds: int = 3600,
    ) -> tuple[str, dict[str, str]]:
        """Generate a pre-signed URL for uploading a file.

        Returns:
            Tuple of (upload_url, required_headers)
        """
        ...

    async def generate_presigned_download_url(
        self,
        storage_key: str,
        expires_in_seconds: int = 3600,
    ) -> str:
        """Generate a pre-signed URL for downloading a file."""
        ...

    async def delete_file(self, storage_key: str) -> bool:
        """Delete a file from storage. Returns True if deleted, False if not found."""
        ...

    async def file_exists(self, storage_key: str) -> bool:
        """Check if a file exists in storage."""
        ...

    async def get_file_size(self, storage_key: str) -> int | None:
        """Get file size in bytes. Returns None if not found."""
        ...


class LocalStorageDriver:
    """Local filesystem storage driver."""

    def __init__(self, base_path: str | None = None):
        self.base_path = Path(base_path or get_settings().local_storage_path).resolve()
        self.base_path.mkdir(parents=True, exist_ok=True)

    def _get_full_path(self, storage_key: str) -> Path:
        """Resolve storage key to full filesystem path with safety checks."""
        # Prevent path traversal, including siblings of the storage root.
        full_path = (self.base_path / storage_key).resolve()
        try:
            full_path.relative_to(self.base_path)
        except ValueError:
            raise ValueError("Invalid storage key: path traversal attempt") from None
        return full_path

    async def generate_presigned_upload_url(
        self,
        storage_key: str,
        content_type: str,
        expires_in_seconds: int = 3600,
    ) -> tuple[str, dict[str, str]]:
        """Generate a local upload endpoint URL."""
        # For local storage, we return a special endpoint that the API will handle
        upload_url = f"/api/internal/storage/local/upload/{storage_key}"
        headers = {
            "Content-Type": content_type,
            "X-Storage-Driver": "local",
        }
        return upload_url, headers

    async def generate_presigned_download_url(
        self,
        storage_key: str,
        expires_in_seconds: int = 3600,
    ) -> str:
        """Generate a local download endpoint URL."""
        return f"/api/internal/storage/local/download/{storage_key}"

    async def delete_file(self, storage_key: str) -> bool:
        """Delete a file from local storage."""
        try:
            full_path = self._get_full_path(storage_key)
            if full_path.exists():
                full_path.unlink()
                return True
            return False
        except ValueError:
            return False

    async def file_exists(self, storage_key: str) -> bool:
        """Check if a file exists in local storage."""
        try:
            full_path = self._get_full_path(storage_key)
            return full_path.exists()
        except ValueError:
            return False

    async def get_file_size(self, storage_key: str) -> int | None:
        """Get file size in bytes."""
        try:
            full_path = self._get_full_path(storage_key)
            if full_path.exists():
                return full_path.stat().st_size
            return None
        except ValueError:
            return None

    async def save_file(self, storage_key: str, content: bytes) -> None:
        """Save file content to local storage (for internal use)."""
        full_path = self._get_full_path(storage_key)
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_bytes(content)


class R2StorageDriver:
    """Cloudflare R2 storage driver."""

    def __init__(
        self,
        account_id: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        bucket_name: str | None = None,
        public_url: str | None = None,
        region: str = "auto",
    ):
        s = get_settings()
        self.account_id = account_id or s.r2_account_id
        self.access_key_id = access_key_id or s.r2_access_key_id
        self.secret_access_key = secret_access_key or s.r2_secret_access_key
        self.bucket_name = bucket_name or s.r2_bucket_name
        self.public_url = public_url or s.r2_public_url
        self.region = region
        self._client: S3Client | None = None

    @property
    def client(self) -> S3Client:
        """Lazy-initialize boto3 client."""
        if self._client is None:
            import boto3  # type: ignore[import-not-found]
            from botocore.config import Config  # type: ignore[import-not-found]

            self._client = boto3.client(
                "s3",
                endpoint_url=f"https://{self.account_id}.r2.cloudflarestorage.com",
                aws_access_key_id=self.access_key_id,
                aws_secret_access_key=self.secret_access_key,
                region_name=self.region,
                config=Config(signature_version="s3v4"),
            )
        return self._client

    def _generate_storage_key(self, prefix: str, original_filename: str) -> str:
        """Generate a unique storage key."""
        # Use UUID + timestamp + sanitized filename
        unique_id = secrets.token_urlsafe(16)
        timestamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
        # Sanitize filename
        safe_name = "".join(c for c in original_filename if c.isalnum() or c in ".-_")
        safe_name = safe_name[:100]
        return f"{prefix}/{timestamp}_{unique_id}_{safe_name}"

    async def generate_presigned_upload_url(
        self,
        storage_key: str,
        content_type: str,
        expires_in_seconds: int = 3600,
    ) -> tuple[str, dict[str, str]]:
        """Generate a pre-signed PUT URL for R2."""
        url: str = self.client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self.bucket_name,
                "Key": storage_key,
                "ContentType": content_type,
            },
            ExpiresIn=expires_in_seconds,
        )
        headers: dict[str, str] = {
            "Content-Type": content_type,
            "X-Storage-Driver": "r2",
        }
        return url, headers

    async def generate_presigned_download_url(
        self,
        storage_key: str,
        expires_in_seconds: int = 3600,
    ) -> str:
        """Generate a pre-signed GET URL for R2."""
        url: str = self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket_name, "Key": storage_key},
            ExpiresIn=expires_in_seconds,
        )
        return url

    async def delete_file(self, storage_key: str) -> bool:
        """Delete a file from R2."""
        try:
            self.client.delete_object(Bucket=self.bucket_name, Key=storage_key)
            return True
        except self.client.exceptions.NoSuchKey:
            return False

    async def file_exists(self, storage_key: str) -> bool:
        """Check if a file exists in R2."""
        try:
            self.client.head_object(Bucket=self.bucket_name, Key=storage_key)
            return True
        except self.client.exceptions.NoSuchKey:
            return False

    async def get_file_size(self, storage_key: str) -> int | None:
        """Get file size in bytes."""
        try:
            response = self.client.head_object(Bucket=self.bucket_name, Key=storage_key)
            content_length = response.get("ContentLength")
            return int(content_length) if content_length is not None else None
        except self.client.exceptions.NoSuchKey:
            return None


def get_storage_driver() -> StorageDriver:
    """Get the configured storage driver."""
    if get_settings().storage_driver == "r2":
        return R2StorageDriver()
    return LocalStorageDriver()


def generate_storage_key(firm_id: UUID, task_id: UUID, request_id: UUID, filename: str) -> str:
    """Generate a unique storage key for an uploaded document."""
    # Format: firm_id/task_id/request_id/uuid_filename
    unique_id = secrets.token_urlsafe(12)
    # Sanitize filename
    safe_name = "".join(c for c in filename if c.isalnum() or c in ".-_")
    safe_name = safe_name[:100]
    return f"{firm_id}/{task_id}/{request_id}/{unique_id}_{safe_name}"


def compute_file_hash(content: bytes) -> str:
    """Compute SHA-256 hash of file content."""
    return hashlib.sha256(content).hexdigest()
