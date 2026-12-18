"""Modul autentikasi OAuth 2.0 dan unggah file ke Google Drive API v3."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

logger = logging.getLogger(__name__)

# Scope minimal agar aplikasi hanya dapat mengelola file yang dibuat oleh aplikasi ini
SCOPES = ["https://www.googleapis.com/auth/drive.file"]


class DriveUploadError(RuntimeError):
    """Exception khusus ketika autentikasi atau unggah ke Google Drive gagal."""


class DriveUploader:
    """Menangani autentikasi OAuth 2.0 Desktop App dan unggah file ke Google Drive."""

    def __init__(
        self,
        credentials_file: Path,
        token_file: Path,
        folder_id: str,
    ) -> None:
        self.credentials_file = credentials_file
        self.token_file = token_file
        self.folder_id = folder_id.strip()
        self._service: Any | None = None

    def _load_or_authenticate(self) -> Credentials:
        """Memuat token tersimpan, refresh jika kedaluwarsa, atau lakukan login OAuth."""
        creds: Credentials | None = None

        if self.token_file.exists():
            try:
                creds = Credentials.from_authorized_user_file(str(self.token_file), SCOPES)
            except Exception as exc:
                logger.warning(
                    "File token.json tidak valid (%s), akan mencoba autentikasi ulang.",
                    exc,
                )
                creds = None

        if creds and creds.valid:
            return creds

        if creds and creds.expired and creds.refresh_token:
            try:
                logger.info("Token akses Google Drive kedaluwarsa, melakukan refresh token...")
                creds.refresh(Request())
                self._save_token(creds)
                return creds
            except RefreshError as exc:
                logger.warning(
                    "Refresh token gagal (%s). Perlu login OAuth ulang melalui browser.",
                    exc,
                )
                creds = None

        if not self.credentials_file.exists():
            raise DriveUploadError(
                f"File credentials tidak ditemukan di {self.credentials_file}. "
                "Silakan unduh OAuth Client ID (Desktop App) dari Google Cloud Console "
                "dan simpan sebagai credentials.json."
            )

        logger.info("Memulai alur login OAuth 2.0 Google Drive melalui browser...")
        flow = InstalledAppFlow.from_client_secrets_file(str(self.credentials_file), SCOPES)
        creds = flow.run_local_server(port=0)
        self._save_token(creds)
        logger.info("Autentikasi Google Drive berhasil. Token disimpan ke %s", self.token_file.name)
        return creds

    def _save_token(self, creds: Credentials) -> None:
        """Menyimpan token OAuth ke token.json."""
        self.token_file.write_text(creds.to_json(), encoding="utf-8")

    def _get_service(self) -> Any:
        """Mengembalikan instance Google Drive service yang aktif dan terautentikasi."""
        creds = self._load_or_authenticate()
        # Bangun ulang service jika belum ada agar selalu memakai kredensial terbaru
        if self._service is None:
            self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
        return self._service

    def upload_file(self, file_path: Path) -> str:
        """Mengunggah satu file gambar ke folder Google Drive yang dikonfigurasi."""
        if not self.folder_id:
            raise DriveUploadError(
                "DRIVE_FOLDER_ID belum diisi di file .env. "
                "Isi ID folder Google Drive tujuan terlebih dahulu."
            )

        if not file_path.exists():
            raise DriveUploadError(f"File lokal tidak ditemukan: {file_path}")

        service = self._get_service()
        file_metadata: dict[str, Any] = {
            "name": file_path.name,
            "parents": [self.folder_id],
        }

        media = MediaFileUpload(str(file_path), mimetype="image/jpeg", resumable=True)
        try:
            uploaded = (
                service.files()
                .create(body=file_metadata, media_body=media, fields="id, name")
                .execute()
            )
            file_id = str(uploaded.get("id", ""))
            logger.info(
                "Berhasil unggah ke Google Drive: %s (ID: %s)",
                file_path.name,
                file_id,
            )
            return file_id
        except HttpError as exc:
            # Reset service agar jika masalah berasal dari token/koneksi, sesi dibangun ulang
            self._service = None
            raise DriveUploadError(f"Google Drive API error saat unggah {file_path.name}: {exc}") from exc
        except Exception as exc:
            self._service = None
            raise DriveUploadError(f"Gagal mengunggah {file_path.name}: {exc}") from exc
        finally:
            # Pastikan file descriptor ditutup di Windows agar penghapusan file lokal tidak terkunci
            fd = getattr(media, "_fd", None)
            if fd is not None and not fd.closed:
                fd.close()
