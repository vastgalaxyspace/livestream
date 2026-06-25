"""
ClevGuard watcher compatibility module.

The active project entry point uses MultiUserWatcher with settings from
app/config/users.json.
"""

from .multi_user_watcher import MultiUserWatcher


async def run_all_users(config_file="app/config/users.json"):
    watcher = MultiUserWatcher(config_file)
    await watcher.run_all_users()
