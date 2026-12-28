"""A small REST client, used by the CLI and to reach a Windows PC for lip files."""

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class Client:
    def __init__(self, url: str, token: str):
        if "://" not in url:
            url = "http://" + url
        self.url, self.token = url.rstrip("/"), token
        self.timeout = 1800  # cloning and first model loads are slow

    def _send(self, method, path, data=None, kind="application/json"):
        request = urllib.request.Request(self.url + path, data=data, method=method,
                                         headers={"Authorization": f"Bearer {self.token}", "Content-Type": kind})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            try:
                message = json.loads(error.read())["error"]
            except (ValueError, KeyError):
                message = error.reason
            raise RuntimeError(f"{self.url}: {message}") from None
        except urllib.error.URLError as error:
            raise RuntimeError(f"Can't reach {self.url}: {error.reason}") from None

    def call(self, method, path, body=None, **query):
        if query:
            path += "?" + urllib.parse.urlencode(query)
        data = None if body is None else json.dumps(body).encode()
        return json.loads(self._send(method, path, data))

    def upload(self, file) -> str:
        file = Path(file)
        name = urllib.parse.quote(file.name)
        return json.loads(self._send("POST", f"/api/uploads?name={name}", file.read_bytes(),
                                     "application/octet-stream"))["id"]

    def download(self, file_id: str, to) -> Path:
        to = Path(to)
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_bytes(self._send("GET", f"/api/files/{urllib.parse.quote(file_id)}"))
        return to
