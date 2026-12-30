"""Deliver finished videos to the user.

Nothing is uploaded unless asked (`--upload` or EDITOR_UPLOAD=gofile). `gofile()` uploads to Gofile and returns a
download page that anyone holding the link can open. Gofile pages have a Download button that
works on phones (on iOS: Download → Files → Share → Save Video). Chat attachments stop at 30 MB. Also send the file in chat when it fits under 30 MB.

"""
import json
import subprocess
from pathlib import Path


def gofile(path) -> str:
    """Upload to Gofile; return the download page URL. The page is public to anyone with the link."""
    r = subprocess.run(["curl", "-sS", "-m", "60", "https://api.gofile.io/servers"], capture_output=True, text=True,
                       check=True)
    server = json.loads(r.stdout)["data"]["servers"][0]["name"]
    r = subprocess.run(["curl", "-sS", "-m", "3600", "-F", f"file=@{path}",
                        f"https://{server}.gofile.io/contents/uploadfile"], capture_output=True, text=True, check=True)
    data = json.loads(r.stdout)
    if data.get("status") != "ok":
        raise RuntimeError(f"Gofile upload failed: {data.get('status')}")
    return data["data"]["downloadPage"]

