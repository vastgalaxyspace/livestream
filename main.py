#!/usr/bin/env python3
"""
LiveStreamData - Main Entry Point
Multi-User Dashboard OCR System
"""

import asyncio
import logging
import os
import sys
from datetime import datetime

# Add the app directory to the Python path.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "app"))


def setup_runtime_logging():
    log_dir = os.path.join(os.path.dirname(__file__), "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(
        log_dir,
        f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log",
    )

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    logging.info("Runtime log file: %s", log_path)


setup_runtime_logging()

from app.core.multi_user_watcher import MultiUserWatcher


async def main():
    """Main entry point for the application."""
    print("LiveStreamData - Multi-User Dashboard OCR System")
    print("=" * 60)

    watcher = MultiUserWatcher("app/config/users.json")
    await watcher.run_all_users()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nShutting down gracefully.")
    except Exception as e:
        print(f"Error: {e}")
