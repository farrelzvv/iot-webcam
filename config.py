"""Konfigurasi aplikasi untuk pengambilan gambar webcam dan unggah ke Google Drive."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def _parse_bool(value: str | None, default: bool = False) -> bool:
    """Mengonversi nilai string environment variable menjadi boolean."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _parse_int(value: str | None, default: int, name: str) -> int:
    """Mengonversi nilai string environment variable menjadi integer dengan validasi."""
    if value is None or not value.strip():
        return default
    try:
        return int(value.strip())
    except ValueError as exc:
        raise ValueError(f"Konfigurasi {name} harus berupa bilangan bulat, bukan '{value}'.") from exc


@dataclass(frozen=True)
class AppConfig:
    """Menyimpan seluruh konfigurasi aplikasi."""

    base_dir: Path
    drive_folder_id: str
    interval_seconds: int
    camera_index: int
    jpeg_quality: int
    delete_local_after_upload: bool
    captures_dir: Path
    credentials_file: Path
    token_file: Path
    log_file: Path
    warmup_frames: int = 10
    max_retries: int = 3
    retry_delay_seconds: int = 5
    download_dir: Path = Path("downloads")
    download_interval_seconds: int = 300
    download_log_file: Path = Path("download.log")
    downloaded_state_file: Path = Path("downloaded.json")

    @classmethod
    def from_env(
        cls,
        env_path: Path | None = None,
        interval_override: int | None = None,
        download_interval_override: int | None = None,
        folder_id_override: str | None = None,
    ) -> AppConfig:
        """Memuat konfigurasi dari file .env dan environment variables."""
        base_dir = Path(__file__).resolve().parent
        dotenv_target = env_path or (base_dir / ".env")
        load_dotenv(dotenv_path=dotenv_target, override=False)

        interval_seconds = (
            interval_override
            if interval_override is not None
            else _parse_int(os.getenv("INTERVAL_SECONDS"), 300, "INTERVAL_SECONDS")
        )
        if interval_seconds <= 0:
            raise ValueError("INTERVAL_SECONDS harus lebih besar dari 0.")

        camera_index = _parse_int(os.getenv("CAMERA_INDEX"), 0, "CAMERA_INDEX")
        if camera_index < 0:
            raise ValueError("CAMERA_INDEX tidak boleh negatif.")

        jpeg_quality = _parse_int(os.getenv("JPEG_QUALITY"), 90, "JPEG_QUALITY")
        if not (1 <= jpeg_quality <= 100):
            raise ValueError("JPEG_QUALITY harus berada di antara 1 dan 100.")

        warmup_frames = _parse_int(os.getenv("WARMUP_FRAMES"), 10, "WARMUP_FRAMES")
        if warmup_frames < 0:
            raise ValueError("WARMUP_FRAMES tidak boleh negatif.")

        max_retries = _parse_int(os.getenv("MAX_RETRIES"), 3, "MAX_RETRIES")
        if max_retries < 0:
            raise ValueError("MAX_RETRIES tidak boleh negatif.")

        retry_delay_seconds = _parse_int(
            os.getenv("RETRY_DELAY_SECONDS"), 5, "RETRY_DELAY_SECONDS"
        )
        if retry_delay_seconds < 0:
            raise ValueError("RETRY_DELAY_SECONDS tidak boleh negatif.")

        drive_folder_id = (
            folder_id_override.strip()
            if folder_id_override is not None
            else os.getenv("DRIVE_FOLDER_ID", "").strip()
        )
        delete_local = _parse_bool(os.getenv("DELETE_LOCAL_AFTER_UPLOAD"), default=False)

        download_interval_seconds = (
            download_interval_override
            if download_interval_override is not None
            else _parse_int(
                os.getenv("DOWNLOAD_INTERVAL_SECONDS"), 300, "DOWNLOAD_INTERVAL_SECONDS"
            )
        )
        if download_interval_seconds <= 0:
            raise ValueError("DOWNLOAD_INTERVAL_SECONDS harus lebih besar dari 0.")

        raw_download_dir = os.getenv("DOWNLOAD_DIR", "downloads").strip() or "downloads"
        download_dir_path = Path(raw_download_dir)
        if not download_dir_path.is_absolute():
            download_dir_path = base_dir / download_dir_path

        return cls(
            base_dir=base_dir,
            drive_folder_id=drive_folder_id,
            interval_seconds=interval_seconds,
            camera_index=camera_index,
            jpeg_quality=jpeg_quality,
            delete_local_after_upload=delete_local,
            captures_dir=base_dir / "captures",
            credentials_file=base_dir / "credentials.json",
            token_file=base_dir / "token.json",
            log_file=base_dir / "app.log",
            warmup_frames=warmup_frames,
            max_retries=max_retries,
            retry_delay_seconds=retry_delay_seconds,
            download_dir=download_dir_path,
            download_interval_seconds=download_interval_seconds,
            download_log_file=base_dir / "download.log",
            downloaded_state_file=base_dir / "downloaded.json",
        )
