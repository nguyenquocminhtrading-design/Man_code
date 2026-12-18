"""Direct-launch PyWebView entrypoint for the Windows desktop application."""
from __future__ import annotations

import ctypes
import logging
import os
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import uvicorn
import webview

APP_NAME = "DOF Export Audit"
logger = logging.getLogger(APP_NAME)


def _app_data_root() -> Path:
    configured = os.environ.get("DOF_APP_DATA_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    roaming = os.environ.get("APPDATA")
    base = Path(roaming) if roaming else Path.home() / "AppData" / "Roaming"
    return (base / APP_NAME).resolve()


def _resource_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def _configure_runtime() -> tuple[Path, Path]:
    app_root = _app_data_root()
    data_dir = app_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    app_root.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        filename=app_root / "desktop.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        encoding="utf-8",
    )

    resources = _resource_root()
    frontend_dir = Path(
        os.environ.get("DOF_FRONTEND_DIR", resources / "frontend_dist")
    ).expanduser().resolve()
    if not (frontend_dir / "index.html").is_file():
        raise FileNotFoundError(f"Không tìm thấy giao diện đã đóng gói: {frontend_dir}")

    os.environ["DOF_DATA_DIR"] = str(data_dir)
    os.environ["DOF_FRONTEND_DIR"] = str(frontend_dir)

    tesseract_dir = resources / "tesseract"
    tesseract_exe = tesseract_dir / "tesseract.exe"
    if getattr(sys, "frozen", False):
        if not tesseract_exe.is_file():
            raise FileNotFoundError(f"Không tìm thấy Tesseract trong gói ứng dụng: {tesseract_exe}")
        tessdata_dir = tesseract_dir / "tessdata"
        if not (tessdata_dir / "eng.traineddata").is_file():
            raise FileNotFoundError(f"Thiếu dữ liệu OCR tiếng Anh: {tessdata_dir}")
        os.environ["DOF_TESSERACT_CMD"] = str(tesseract_exe)
        os.environ["TESSDATA_PREFIX"] = str(tessdata_dir)
        os.environ["PATH"] = str(tesseract_dir) + os.pathsep + os.environ.get("PATH", "")

    return app_root, data_dir


def _free_local_socket() -> socket.socket:
    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server_socket.bind(("127.0.0.1", 0))
    server_socket.listen(socket.SOMAXCONN)
    return server_socket


def _run_server(server: uvicorn.Server, server_socket: socket.socket) -> None:
    try:
        server.run(sockets=[server_socket])
    except Exception:
        logger.exception("FastAPI server stopped unexpectedly")


def _wait_for_server(port: int, server: uvicorn.Server, thread: threading.Thread) -> None:
    deadline = time.monotonic() + 45
    health_url = f"http://127.0.0.1:{port}/api/health"
    while time.monotonic() < deadline:
        if not thread.is_alive():
            raise RuntimeError("API đã dừng trước khi giao diện khởi động. Xem desktop.log.")
        try:
            with urlopen(health_url, timeout=1) as response:
                if response.status == 200:
                    return
        except (OSError, URLError):
            time.sleep(0.2)
    server.should_exit = True
    raise TimeoutError("API không sẵn sàng sau 45 giây. Xem desktop.log.")


def _show_error(message: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)
    except (AttributeError, OSError):
        logger.error("%s", message)


def main() -> None:
    server: uvicorn.Server | None = None
    server_thread: threading.Thread | None = None
    server_socket: socket.socket | None = None
    try:
        _configure_runtime()
        logging.getLogger("uvicorn.error").setLevel(logging.WARNING)

        from main import app

        server_socket = _free_local_socket()
        port = int(server_socket.getsockname()[1])
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_config=None,
            access_log=False,
        )
        server = uvicorn.Server(config)
        server_thread = threading.Thread(
            target=_run_server,
            args=(server, server_socket),
            name="dof-audit-api",
            daemon=True,
        )
        server_thread.start()
        _wait_for_server(port, server, server_thread)

        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.create_window(
            title="DOF • Audit Chứng Từ Xuất Khẩu",
            url=f"http://127.0.0.1:{port}/",
            width=1440,
            height=960,
            min_size=(980, 700),
        )
        webview.start()
    except Exception as exc:
        logger.exception("Desktop app startup failed")
        _show_error(
            f"Không mở được {APP_NAME}.\n\n{exc}\n\n"
            f"Log chi tiết: {_app_data_root() / 'desktop.log'}"
        )
    finally:
        if server is not None:
            server.should_exit = True
        if server_socket is not None:
            try:
                server_socket.close()
            except OSError:
                logger.exception("Could not close the local API socket")
        if server_thread is not None:
            server_thread.join(timeout=10)
            if server_thread.is_alive():
                logger.error("Local API thread did not stop after the window closed")


if __name__ == "__main__":
    main()
