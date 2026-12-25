"""Entry point dan penjadwal utama pengunduh foto otomatis dari Google Drive."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Callable, TypeVar

from config import AppConfig
from drive_downloader import DriveDownloader

T = TypeVar("T")

logger = logging.getLogger("iot_downloader")


def setup_logging(log_file: Path) -> None:
    """Mengatur logging ke console dan file download.log."""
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
    """Mem-parsing argumen command line untuk program downloader."""
    parser = argparse.ArgumentParser(
        description="Aplikasi IoT: unduh gambar berkala dari folder Google Drive ke lokal."
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Jalankan satu siklus pengecekan dan pengunduhan lalu berhenti.",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=None,
        metavar="DETIK",
        help="Override interval pengecekan dalam detik (contoh: --interval 15).",
    )
    parser.add_argument(
        "--folder-id",
        type=str,
        default=None,
        metavar="ID",
        help="Override DRIVE_FOLDER_ID dari file .env.",
    )
    return parser.parse_args(argv)


def _run_with_retry(
    action_name: str,
    func: Callable[[], T],
    max_retries: int,
    retry_delay: int,
    stop_event: threading.Event,
) -> T | None:
    """Menjalankan aksi dengan retry maksimal N kali saat gagal tanpa membuat program crash."""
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


def run_cycle(
    config: AppConfig,
    downloader: DriveDownloader,
    stop_event: threading.Event,
) -> None:
    """Menjalankan satu siklus: list file di Drive, saring file baru, unduh, dan catat ringkasan."""
    logger.info("=== Memulai siklus sinkronisasi Google Drive ===")
    drive_files = _run_with_retry(
        action_name="Mengambil daftar file Google Drive",
        func=downloader.list_image_files,
        max_retries=config.max_retries,
        retry_delay=config.retry_delay_seconds,
        stop_event=stop_event,
    )

    if drive_files is None:
        logger.info("Ringkasan siklus: file di Drive=0 | file baru=0 | berhasil=0 | gagal=0")
        logger.info("=== Siklus selesai (daftar file gagal diambil) ===")
        return

    state = downloader.load_downloaded_state()
    new_files = downloader.filter_new_files(drive_files, state)

    success_count = 0
    failed_count = 0

    for item in new_files:
        if stop_event.is_set():
            break

        local_path = _run_with_retry(
            action_name=f"Unduh {item.name}",
            func=lambda target=item: downloader.download_file(target, stop_event=stop_event),
            max_retries=config.max_retries,
            retry_delay=config.retry_delay_seconds,
            stop_event=stop_event,
        )

        if local_path is not None:
            downloader.mark_downloaded(state, item, local_path)
            downloader.save_downloaded_state(state)
            success_count += 1
        else:
            failed_count += 1

    logger.info(
        "Ringkasan siklus: file di Drive=%d | file baru=%d | berhasil=%d | gagal=%d",
        len(drive_files),
        len(new_files),
        success_count,
        failed_count,
    )
    logger.info("=== Siklus selesai ===")


def main(argv: list[str] | None = None) -> int:
    """Fungsi utama aplikasi pengunduh foto Google Drive."""
    args = parse_args(argv)

    try:
        config = AppConfig.from_env(
            download_interval_override=args.interval,
            folder_id_override=args.folder_id,
        )
    except ValueError as exc:
        print(f"Kesalahan konfigurasi: {exc}", file=sys.stderr)
        return 1

    setup_logging(config.download_log_file)
    stop_event = threading.Event()

    def _handle_signal(signum: int, _frame: object) -> None:
        logger.info("Sinyal berhenti (%s) diterima. Menutup aplikasi dengan rapi...", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    downloader = DriveDownloader(
        credentials_file=config.credentials_file,
        token_file=config.token_file,
        folder_id=config.drive_folder_id,
        download_dir=config.download_dir,
        state_file=config.downloaded_state_file,
    )

    logger.info(
        "Downloader dimulai | folder_id=%s | download_dir=%s | interval=%d detik | mode=%s",
        config.drive_folder_id or "(kosong)",
        config.download_dir.name,
        config.download_interval_seconds,
        "once" if args.once else "scheduler",
    )

    try:
        next_run = time.monotonic()
        while not stop_event.is_set():
            run_cycle(config=config, downloader=downloader, stop_event=stop_event)

            if args.once or stop_event.is_set():
                break

            # Hitung jadwal berikutnya berbasis waktu mulai agar interval tidak mengalami drift
            next_run += config.download_interval_seconds
            now = time.monotonic()
            if next_run < now:
                missed_slots = int((now - next_run) // config.download_interval_seconds) + 1
                next_run += missed_slots * config.download_interval_seconds

            wait_seconds = max(0.0, next_run - now)
            logger.info("Menunggu %.1f detik menuju siklus berikutnya...", wait_seconds)
            if stop_event.wait(timeout=wait_seconds):
                break
    except KeyboardInterrupt:
        logger.info("Program dihentikan oleh pengguna (Ctrl+C).")
        stop_event.set()
    finally:
        logger.info("Aplikasi downloader berhenti dengan rapi.")
        logging.shutdown()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
