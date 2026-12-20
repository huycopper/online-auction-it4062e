"""python -m auction_client --host 127.0.0.1 --port 5500"""

from __future__ import annotations

import argparse
import sys

from PySide6.QtWidgets import QApplication

from .main_window import MainWindow


def main() -> int:
    parser = argparse.ArgumentParser(prog="auction_client", description="Client đấu giá trực tuyến (OAP v1.1)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5500)
    parser.add_argument("--fake-delay-ms", type=int, default=0,
                        help="chỉ để demo: giữ mỗi request ngần này mili giây trước khi gửi, giả làm mạng chậm")
    args = parser.parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName("Online Auction")
    window = MainWindow(args.host, args.port, max(0, args.fake_delay_ms) / 1000)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
