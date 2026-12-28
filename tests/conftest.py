# ==============================================================================
# MediaVault Pro v7.0 (FastAPI) — Shared Pytest Fixtures & Test Helpers
# ==============================================================================

import gc
import os
import sys
import tempfile
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from app import create_app


class MediaVaultTestEnv:
    """Holds isolated per-test paths, FastAPI app, and TestClient."""

    def __init__(self):
        self._orig_db_file = config.DB_FILE
        self._orig_backup_dir = config.BACKUP_DIR
        self._orig_log_dir = config.LOG_DIR
        self._orig_key_file = config.KEY_STORAGE_FILE
        self._orig_master_env = os.environ.get("MEDIAVAULT_MASTER_KEY")
        self._orig_prev_env = os.environ.get("MEDIAVAULT_PREVIOUS_KEYS")
        self._orig_mal_cid = os.environ.get("MAL_CLIENT_ID")

        self.temp_dir = tempfile.TemporaryDirectory(
            prefix="mv_v70_fastapi_test_",
            ignore_cleanup_errors=True,
        )
        self.db_path = os.path.join(self.temp_dir.name, "test_mediavault.db")
        self.backup_dir = os.path.join(self.temp_dir.name, "backups")
        self.log_dir = os.path.join(self.temp_dir.name, "logs")
        self.key_file = os.path.join(self.temp_dir.name, ".mediavault.key")

        os.environ.pop("MEDIAVAULT_MASTER_KEY", None)
        os.environ.pop("MEDIAVAULT_PREVIOUS_KEYS", None)
        os.environ["MAL_CLIENT_ID"] = "test-mal-client-id"

        config.DB_FILE = self.db_path
        config.BACKUP_DIR = self.backup_dir
        config.LOG_DIR = self.log_dir
        config.KEY_STORAGE_FILE = self.key_file

        self.app = create_app({
            "TESTING": True,
            "DB_FILE": self.db_path,
            "BACKUP_DIR": self.backup_dir,
            "LOG_DIR": self.log_dir,
            "KEY_STORAGE_FILE": self.key_file,
        })
        self.client = TestClient(self.app)
        self.hdrs = {"X-Requested-With": "MediaVault"}

    def new_client(self) -> TestClient:
        """Creates a separate TestClient with its own independent cookie jar."""
        return TestClient(self.app)

    def setup_admin(self, username: str = "admin", password: str = "AdminPassword9"):
        resp = self.client.post(
            "/api/auth/setup",
            json={"username": username, "password": password},
            headers=self.hdrs,
        )
        return resp, resp.json()

    def close(self):
        if self._orig_master_env is not None:
            os.environ["MEDIAVAULT_MASTER_KEY"] = self._orig_master_env
        else:
            os.environ.pop("MEDIAVAULT_MASTER_KEY", None)

        if self._orig_prev_env is not None:
            os.environ["MEDIAVAULT_PREVIOUS_KEYS"] = self._orig_prev_env
        else:
            os.environ.pop("MEDIAVAULT_PREVIOUS_KEYS", None)

        if self._orig_mal_cid is not None:
            os.environ["MAL_CLIENT_ID"] = self._orig_mal_cid
        else:
            os.environ.pop("MAL_CLIENT_ID", None)

        config.DB_FILE = self._orig_db_file
        config.BACKUP_DIR = self._orig_backup_dir
        config.LOG_DIR = self._orig_log_dir
        config.KEY_STORAGE_FILE = self._orig_key_file

        gc.collect()
        self.temp_dir.cleanup()


@pytest.fixture
def mv_env():
    env = MediaVaultTestEnv()
    try:
        yield env
    finally:
        env.close()