"""Modul pencatatan daftar, unduh file gambar dari Google Drive, dan pengelolaan state lokal."""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

logger = logging.getLogger(__name__)

# Menggunakan scope yang sama dengan drive_uploader.py agar token.json tetap kompatibel
SCOPES = ["https://www.googleapis.com/auth/drive.file"]


class DriveDownloadError(RuntimeError):
    """Exception khusus ketika operasi daftar atau unduh Google Drive gagal."""


@dataclass(frozen=True)
class DriveImageFile:
    """Representasi metadata file gambar dari Google Drive."""

    file_id: str
    name: str
    mime_type: str


class DriveDownloader:
    """Menangani autentikasi OAuth 2.0, listing gambar, unduh aman (.part), dan state unduhan."""

    def __init__(
        self,
        credentials_file: Path,
        token_file: Path,
        folder_id: str,
        download_dir: Path,
        state_file: Path,
    ) -> None:
        self.credentials_file = credentials_file
        self.token_file = token_file
        self.folder_id = folder_id.strip()
        self.download_dir = download_dir
        self.state_file = state_file
        self._service: Any | None = None

    def _load_or_authenticate(self) -> Credentials:
        """Memuat token.json, melakukan refresh otomatis bila kedaluwarsa, atau login ulang."""
        creds: Credentials | None = None

        if self.token_file.exists():
            try:
                creds = Credentials.from_authorized_user_file(str(self.token_file), SCOPES)
            except Exception as exc:
                logger.warning(
                    "File token.json tidak valid (%s), perlu autentikasi ulang.",
                    exc,
                )
                creds = None

        if creds and creds.valid:
            return creds

        if creds and creds.expired and creds.refresh_token:
            try:
                logger.info("Token akses kedaluwarsa, melakukan refresh token otomatis...")
                creds.refresh(Request())
                self._save_token(creds)
                return creds
            except RefreshError as exc:
                raise DriveDownloadError(
                    f"Refresh token gagal ({exc}). Hapus token.json dan lakukan login ulang."
                ) from exc

        if not self.credentials_file.exists():
            raise DriveDownloadError(
                f"File credentials tidak ditemukan di {self.credentials_file}. "
                "Pastikan credentials.json tersedia di folder proyek."
            )

        logger.info("Memulai alur login OAuth 2.0 Google Drive melalui browser...")
        flow = InstalledAppFlow.from_client_secrets_file(str(self.credentials_file), SCOPES)
        creds = flow.run_local_server(port=0)
        self._save_token(creds)
        logger.info("Autentikasi berhasil. Token disimpan ke %s", self.token_file.name)
        return creds

    def _save_token(self, creds: Credentials) -> None:
        """Menyimpan token OAuth ke token.json."""
        self.token_file.write_text(creds.to_json(), encoding="utf-8")

    def _get_service(self) -> Any:
        """Mengembalikan instance Google Drive API v3 service yang terautentikasi."""
        creds = self._load_or_authenticate()
        if self._service is None:
            self._service = build("drive", "v3", credentials=creds, cache_discovery=False)
        return self._service

    def load_downloaded_state(self) -> dict[str, dict[str, str]]:
        """Membaca catatan file yang sudah pernah diunduh dari downloaded.json."""
        if not self.state_file.exists():
            return {}
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {
                    str(file_id): dict(meta)
                    for file_id, meta in raw.items()
                    if isinstance(meta, dict)
                }
        except Exception as exc:
            logger.warning(
                "Gagal membaca %s (%s). Memulai dengan state kosong.",
                self.state_file.name,
                exc,
            )
        return {}

    def save_downloaded_state(self, state: dict[str, dict[str, str]]) -> None:
        """Menyimpan catatan file terunduh ke downloaded.json."""
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(
            json.dumps(state, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def list_image_files(self) -> list[DriveImageFile]:
        """Mengambil seluruh daftar file gambar (bukan trashed) di folder Drive dengan pagination."""
        if not self.folder_id:
            raise DriveDownloadError(
                "DRIVE_FOLDER_ID belum diisi di .env maupun melalui argumen --folder-id."
            )

        service = self._get_service()
        query = (
            f"'{self.folder_id}' in parents "
            "and mimeType contains 'image/' "
            "and trashed = false"
        )

        files: list[DriveImageFile] = []
        page_token: str | None = None

        try:
            while True:
                response = (
                    service.files()
                    .list(
                        q=query,
                        spaces="drive",
                        fields="nextPageToken, files(id, name, mimeType)",
                        orderBy="createdTime asc",
                        pageSize=100,
                        pageToken=page_token,
                    )
                    .execute()
                )
                for item in response.get("files", []):
                    file_id = str(item.get("id", "")).strip()
                    name = Path(str(item.get("name", ""))).name
                    mime_type = str(item.get("mimeType", ""))
                    if file_id and name:
                        files.append(
                            DriveImageFile(
                                file_id=file_id,
                                name=name,
                                mime_type=mime_type,
                            )
                        )

                page_token = response.get("nextPageToken")
                if not page_token:
                    break

            return files
        except HttpError as exc:
            self._service = None
            raise DriveDownloadError(f"Google Drive API error saat mengambil daftar file: {exc}") from exc
        except Exception as exc:
            self._service = None
            raise DriveDownloadError(f"Gagal mengambil daftar file dari Google Drive: {exc}") from exc

    def filter_new_files(
        self,
        drive_files: list[DriveImageFile],
        state: dict[str, dict[str, str]],
    ) -> list[DriveImageFile]:
        """Menyaring hanya file baru atau file yang salinan lokalnya sudah dihapus manual."""
        pending: list[DriveImageFile] = []
        for item in drive_files:
            entry = state.get(item.file_id)
            if entry is None:
                pending.append(item)
                continue

            # Jika pernah tercatat di downloaded.json tetapi file lokalnya hilang, unduh ulang
            recorded_name = Path(str(entry.get("name", item.name))).name
            local_path = self.download_dir / recorded_name
            if not local_path.exists():
                logger.info(
                    "File lokal %s tidak ditemukan (terhapus manual), dijadwalkan unduh ulang.",
                    recorded_name,
                )
                pending.append(item)

        return pending

    def download_file(
        self,
        drive_file: DriveImageFile,
        stop_event: threading.Event | None = None,
    ) -> Path:
        """Mengunduh satu file gambar ke file sementara (.part) lalu me-rename saat selesai."""
        self.download_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(drive_file.name).name
        target_path = self.download_dir / safe_name
        temp_path = self.download_dir / f"{safe_name}.part"

        service = self._get_service()
        request = service.files().get_media(fileId=drive_file.file_id)

        try:
            with open(temp_path, "wb") as fh:
                downloader = MediaIoBaseDownload(fh, request)
                done = False
                while not done:
                    if stop_event is not None and stop_event.is_set():
                        raise DriveDownloadError("Proses unduh dibatalkan oleh sinyal berhenti.")
                    _, done = downloader.next_chunk()

            # Rename atomik setelah file selesai ditulis penuh agar tidak ada file korup/setengah jadi
            temp_path.replace(target_path)
            logger.info("Berhasil mengunduh: %s (ID: %s)", target_path.name, drive_file.file_id)
            return target_path
        except HttpError as exc:
            self._service = None
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)
            raise DriveDownloadError(
                f"Google Drive API error saat mengunduh {safe_name}: {exc}"
            ) from exc
        except Exception as exc:
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)
            if not isinstance(exc, DriveDownloadError):
                self._service = None
                raise DriveDownloadError(f"Gagal mengunduh {safe_name}: {exc}") from exc
            raise

    @staticmethod
    def mark_downloaded(
        state: dict[str, dict[str, str]],
        drive_file: DriveImageFile,
        local_path: Path,
    ) -> None:
        """Mencatat metadata file yang berhasil diunduh ke dictionary state."""
        state[drive_file.file_id] = {
            "name": local_path.name,
            "mime_type": drive_file.mime_type,
            "downloaded_at": datetime.now().isoformat(timespec="seconds"),
        }
