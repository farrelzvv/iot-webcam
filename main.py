"""Entry point dan penjadwal utama aplikasi IoT webcam ke Google Drive."""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Callable, TypeVar

from camera import CameraError, WebcamCapture
from config import AppConfig
from drive_uploader import DriveUploadError, DriveUploader

T = TypeVar("T")

logger = logging.getLogger("iot_webcam")
PENDING_STATE_FILENAME = ".pending_uploads.json"


def setup_logging(log_file: Path) -> None:
    """Mengatur logging ke console dan file app.log."""
    log_format = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    date_format = "%Y-%m-%d %H:%M:%S"
    formatter = logging.Formatter(log_format, datefmt=date_format)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.handlers.clear()

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)

    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)

    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Mem-parsing argumen command line."""
    parser = argparse.ArgumentParser(
        description="Aplikasi IoT: ambil gambar webcam berkala dan unggah ke Google Drive."
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Jalankan satu siklus (ambil gambar dan coba unggah) lalu berhenti.",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=None,
        metavar="DETIK",
        help="Override interval pengambilan gambar dalam detik (contoh: --interval 10).",
    )
    return parser.parse_args(argv)


def _load_pending_uploads(state_file: Path) -> list[str]:
    """Membaca daftar nama file yang tertunda unggah dari file state JSON."""
    if not state_file.exists():
        return []
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(item) for item in data]
    except Exception as exc:
        logger.warning("Gagal membaca state unggahan tertunda (%s): %s", state_file.name, exc)
    return []


def _save_pending_uploads(state_file: Path, pending: list[str]) -> None:
    """Menyimpan daftar nama file yang tertunda unggah ke file state JSON."""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(pending, indent=2), encoding="utf-8")


def _run_with_retry(
    action_name: str,
    func: Callable[[], T],
    max_retries: int,
    retry_delay: int,
    stop_event: threading.Event,
) -> T | None:
    """Menjalankan aksi dengan mekanisme retry maksimal N kali saat gagal."""
    total_attempts = max_retries + 1
    for attempt in range(1, total_attempts + 1):
        if stop_event.is_set():
            return None
        try:
            return func()
        except Exception as exc:
            if attempt <= max_retries:
                logger.error(
                    "%s gagal (percobaan %d/%d): %s. Mencoba ulang dalam %d detik...",
                    action_name,
                    attempt,
                    total_attempts,
                    exc,
                    retry_delay,
                )
                if stop_event.wait(timeout=retry_delay):
                    return None
            else:
                logger.error(
                    "%s gagal setelah %d kali retry: %s. Lanjut ke proses berikutnya.",
                    action_name,
                    max_retries,
                    exc,
                )
    return None


def _process_pending_uploads(
    config: AppConfig,
    uploader: DriveUploader,
    pending_files: list[str],
    state_file: Path,
    stop_event: threading.Event,
) -> None:
    """Mengunggah seluruh file yang masih tertunda di antrean lokal."""
    if not pending_files:
        return

    logger.info("Memproses %d file dalam antrean unggah...", len(pending_files))
    for filename in list(pending_files):
        if stop_event.is_set():
            break

        file_path = config.captures_dir / filename
        if not file_path.exists():
            logger.warning("File tertunda %s sudah tidak ada di lokal, dihapus dari antrean.", filename)
            pending_files.remove(filename)
            _save_pending_uploads(state_file, pending_files)
            continue

        file_id = _run_with_retry(
            action_name=f"Unggah {filename}",
            func=lambda path=file_path: uploader.upload_file(path),
            max_retries=config.max_retries,
            retry_delay=config.retry_delay_seconds,
            stop_event=stop_event,
        )

        if file_id is not None:
            pending_files.remove(filename)
            _save_pending_uploads(state_file, pending_files)
            if config.delete_local_after_upload:
                try:
                    file_path.unlink()
                    logger.info("File lokal dihapus setelah unggah berhasil: %s", filename)
                except OSError as exc:
                    logger.warning("Gagal menghapus file lokal %s: %s", filename, exc)


def run_cycle(
    config: AppConfig,
    camera: WebcamCapture,
    uploader: DriveUploader,
    pending_files: list[str],
    state_file: Path,
    stop_event: threading.Event,
) -> None:
    """Menjalankan satu siklus penuh: ambil gambar webcam lalu unggah file tertunda dan baru."""
    logger.info("=== Memulai siklus pengambilan gambar ===")
    captured_path = _run_with_retry(
        action_name="Pengambilan gambar webcam",
        func=lambda: camera.capture_image(config.captures_dir),
        max_retries=config.max_retries,
        retry_delay=config.retry_delay_seconds,
        stop_event=stop_event,
    )

    if captured_path is not None and captured_path.name not in pending_files:
        pending_files.append(captured_path.name)
        _save_pending_uploads(state_file, pending_files)

    if stop_event.is_set():
        return

    _process_pending_uploads(
        config=config,
        uploader=uploader,
        pending_files=pending_files,
        state_file=state_file,
        stop_event=stop_event,
    )
    logger.info("=== Siklus selesai ===")


def main(argv: list[str] | None = None) -> int:
    """Fungsi utama aplikasi."""
    args = parse_args(argv)

    try:
        config = AppConfig.from_env(interval_override=args.interval)
    except ValueError as exc:
        print(f"Kesalahan konfigurasi: {exc}", file=sys.stderr)
        return 1

    setup_logging(config.log_file)
    stop_event = threading.Event()

    def _handle_signal(signum: int, _frame: object) -> None:
        logger.info("Sinyal berhenti (%s) diterima. Menutup aplikasi dengan rapi...", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    camera = WebcamCapture(
        camera_index=config.camera_index,
        jpeg_quality=config.jpeg_quality,
        warmup_frames=config.warmup_frames,
    )
    uploader = DriveUploader(
        credentials_file=config.credentials_file,
        token_file=config.token_file,
        folder_id=config.drive_folder_id,
    )
    state_file = config.captures_dir / PENDING_STATE_FILENAME
    pending_files = _load_pending_uploads(state_file)

    logger.info(
        "Aplikasi dimulai | camera_index=%d | interval=%d detik | delete_local=%s | mode=%s",
        config.camera_index,
        config.interval_seconds,
        config.delete_local_after_upload,
        "once" if args.once else "scheduler",
    )

    try:
        next_run = time.monotonic()
        while not stop_event.is_set():
            run_cycle(
                config=config,
                camera=camera,
                uploader=uploader,
                pending_files=pending_files,
                state_file=state_file,
                stop_event=stop_event,
            )

            if args.once or stop_event.is_set():
                break

            # Hitung waktu siklus berikutnya berbasis waktu awal agar interval tidak drift
            next_run += config.interval_seconds
            now = time.monotonic()
            if next_run < now:
                missed_slots = int((now - next_run) // config.interval_seconds) + 1
                next_run += missed_slots * config.interval_seconds

            wait_seconds = max(0.0, next_run - now)
            logger.info("Menunggu %.1f detik menuju siklus berikutnya...", wait_seconds)
            if stop_event.wait(timeout=wait_seconds):
                break
    except KeyboardInterrupt:
        logger.info("Program dihentikan oleh pengguna (Ctrl+C).")
        stop_event.set()
    finally:
        camera.release()
        logger.info("Webcam dilepas dan aplikasi berhenti dengan rapi.")
        logging.shutdown()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
