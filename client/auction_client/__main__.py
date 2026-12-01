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
    args = parser.parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName("Online Auction")
    window = MainWindow(args.host, args.port)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
