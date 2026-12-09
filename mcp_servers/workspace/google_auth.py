import argparse
import os
from pathlib import Path

from mcp_servers.workspace.google_calendar import CALENDAR_SCOPES


def authorize(client_secrets_file: str, token_file: str) -> None:
    if not os.path.isfile(client_secrets_file):
        raise FileNotFoundError(
            f"OAuth client JSON was not found at {client_secrets_file!r}."
        )

    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(
        client_secrets_file,
        scopes=CALENDAR_SCOPES,
    )
    credentials = flow.run_local_server(
        host="localhost",
        port=0,
        open_browser=True,
        access_type="offline",
        prompt="consent",
    )
    target = Path(token_file)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(credentials.to_json(), encoding="utf-8")
    if os.name != "nt":
        target.chmod(0o600)
    print(f"Google Calendar authorization saved to {target}.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Authorize GigBid to read availability and create tentative holds."
    )
    parser.add_argument(
        "--client-secrets",
        default=os.environ.get(
            "GOOGLE_CALENDAR_CLIENT_SECRET_FILE",
            ".secrets/google-calendar-client.json",
        ),
    )
    parser.add_argument(
        "--token-file",
        default=os.environ.get(
            "GOOGLE_CALENDAR_TOKEN_FILE",
            ".secrets/google-calendar-token.json",
        ),
    )
    args = parser.parse_args()
    authorize(args.client_secrets, args.token_file)


if __name__ == "__main__":
    main()
