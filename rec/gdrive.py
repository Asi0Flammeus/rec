"""Google Drive sync for uploading recording folders."""

from __future__ import annotations

import json
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from rec.config import Config

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
SYNC_STATE_FILE = ".sync_state.json"


class DriveSync:
    """Sync local recording folders to Google Drive."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.creds_path = config.paths.resolve("gdrive_credentials")
        self.token_path = config.paths.resolve("gdrive_token")
        self.service = None

    def authenticate(self) -> None:
        """Run OAuth2 flow and save credentials."""
        flow = InstalledAppFlow.from_client_secrets_file(
            str(self.creds_path), scopes=SCOPES
        )
        creds = flow.run_local_server(port=0)
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(creds.to_json())
        print(f"Authenticated successfully. Token saved to {self.token_path}")

    def _get_service(self):
        """Return cached Drive API service, building it on first call."""
        if self.service:
            return self.service

        if not self.token_path.exists():
            raise RuntimeError("Not authenticated. Run `rec auth` first.")

        creds = Credentials.from_authorized_user_file(str(self.token_path), SCOPES)

        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            self.token_path.write_text(creds.to_json())
        elif not creds.valid:
            raise RuntimeError("Not authenticated. Run `rec auth` first.")

        self.service = build("drive", "v3", credentials=creds)
        return self.service

    def _find_or_create_folder(self, name: str, parent_id: str) -> str:
        """Find existing folder or create a new one under parent_id."""
        service = self._get_service()
        query = (
            f"name='{name}' and '{parent_id}' in parents "
            f"and mimeType='application/vnd.google-apps.folder' and trashed=false"
        )
        results = (
            service.files()
            .list(q=query, spaces="drive", fields="files(id)")
            .execute()
        )
        files = results.get("files", [])
        if files:
            return files[0]["id"]

        metadata = {
            "name": name,
            "mimeType": "application/vnd.google-apps.folder",
            "parents": [parent_id],
        }
        folder = service.files().create(body=metadata, fields="id").execute()
        return folder["id"]

    def upload_folder(self, local_folder: Path, project: str) -> None:
        """Upload files from local_folder to the project's Drive folder."""
        project_cfg = self.config.projects.get(project)
        if not project_cfg or not project_cfg.gdrive_folder_id:
            return

        parent_id = project_cfg.gdrive_folder_id
        folder_id = self._find_or_create_folder(local_folder.name, parent_id)
        service = self._get_service()

        # Load sync state
        sync_state_path = local_folder / SYNC_STATE_FILE
        if sync_state_path.exists():
            sync_state = json.loads(sync_state_path.read_text())
        else:
            sync_state = {}

        for file_path in sorted(local_folder.iterdir()):
            if not file_path.is_file() or file_path.name == SYNC_STATE_FILE:
                continue

            mtime = str(file_path.stat().st_mtime)
            if sync_state.get(file_path.name) == mtime:
                continue

            media = MediaFileUpload(str(file_path), resumable=True)

            # Check if file already exists in Drive folder
            query = (
                f"name='{file_path.name}' and '{folder_id}' in parents "
                f"and trashed=false"
            )
            existing = (
                service.files()
                .list(q=query, spaces="drive", fields="files(id)")
                .execute()
                .get("files", [])
            )

            if existing:
                service.files().update(
                    fileId=existing[0]["id"], media_body=media
                ).execute()
            else:
                metadata = {"name": file_path.name, "parents": [folder_id]}
                service.files().create(
                    body=metadata, media_body=media, fields="id"
                ).execute()

            sync_state[file_path.name] = mtime

        sync_state_path.write_text(json.dumps(sync_state, indent=2))
