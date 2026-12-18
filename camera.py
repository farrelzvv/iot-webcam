"""Modul pengambilan gambar dari webcam menggunakan OpenCV."""

from __future__ import annotations

import logging
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import cv2

logger = logging.getLogger(__name__)


class CameraError(RuntimeError):
    """Exception khusus ketika operasi webcam mengalami kegagalan."""


class WebcamCapture:
    """Mengelola koneksi webcam dan pengambilan gambar berformat JPEG."""

    def __init__(
        self,
        camera_index: int = 0,
        jpeg_quality: int = 90,
        warmup_frames: int = 10,
    ) -> None:
        self.camera_index = camera_index
        self.jpeg_quality = jpeg_quality
        self.warmup_frames = warmup_frames
        self._cap: Optional[cv2.VideoCapture] = None

    def _open_camera(self) -> cv2.VideoCapture:
        """Membuka perangkat webcam menggunakan backend DirectShow di Windows."""
        backend = cv2.CAP_DSHOW if sys.platform.startswith("win") else cv2.CAP_ANY
        cap = cv2.VideoCapture(self.camera_index, backend)
        if not cap.isOpened():
            cap.release()
            raise CameraError(
                f"Gagal membuka webcam pada index {self.camera_index} "
                "(pastikan kamera tidak dipakai aplikasi lain dan izin kamera aktif)."
            )
        self._cap = cap
        return cap

    def release(self) -> None:
        """Melepaskan resource webcam jika masih terbuka."""
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception as exc:  # pragma: no cover - pengamanan saat shutdown
                logger.warning("Gagal melepaskan webcam dengan bersih: %s", exc)
            finally:
                self._cap = None

    def capture_image(self, output_dir: Path) -> Path:
        """Mengambil satu frame dari webcam setelah warm-up dan menyimpannya ke file JPEG."""
        output_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        output_path = output_dir / f"capture_{timestamp}.jpg"

        cap = self._open_camera()
        try:
            # Buang beberapa frame awal agar sensor cahaya dan fokus kamera stabil
            for _ in range(self.warmup_frames):
                cap.read()
                time.sleep(0.05)

            success, frame = cap.read()
            if not success or frame is None:
                raise CameraError("Webcam terbuka, tetapi gagal membaca frame gambar.")

            encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality]
            saved = cv2.imwrite(str(output_path), frame, encode_params)
            if not saved:
                raise CameraError(f"Gagal menyimpan gambar ke {output_path}.")

            logger.info("Gambar berhasil diambil dan disimpan: %s", output_path.name)
            return output_path
        finally:
            self.release()
