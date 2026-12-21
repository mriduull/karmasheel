"""Print a page to PDF with a local Chromium browser. Development only.

The page is served from memory to a browser whose only route to any network is
that same server, so nothing else can load whatever the markup asks for:

* every request, including to loopback addresses, goes to this server as its
  proxy, which knows one address and refuses the rest;
* the page has an HTTP origin, from which Chromium does not open local files;
* a Content-Security-Policy header turns scripts off and allows only inline
  styles, pictures and fonts. The first two measures do not depend on it.

Chromium's own switch for turning scripts off also breaks its PDF printing.
"""

import secrets
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONTENT_SECURITY_POLICY = (
    "default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src data:; "
    "form-action 'none'; base-uri 'none'; sandbox"
)


class _PageHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        # A browser sends its proxy the full address.
        if self.path != self.server.page_url:
            self.server.refused.append(self.path)
            self.send_error(403)
            return
        self.server.page_served = True
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(self.server.page)))
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(self.server.page)

    def do_CONNECT(self):
        self.server.refused.append(self.path)
        self.send_error(403)

    def log_message(self, *args):
        pass


def print_to_pdf(executable, html, timeout=30):
    """Return the PDF, or ``None`` if the browser could not print the page."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), _PageHandler)
    server.daemon_threads = True
    server.page = html.encode("utf-8")
    server.page_url = f"http://cv.invalid/{secrets.token_urlsafe(24)}"
    server.page_served = False
    server.refused = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(
            prefix="workforce-matching-cv-", ignore_cleanup_errors=True
        ) as folder:
            pdf_path = Path(folder) / "cv.pdf"
            result = subprocess.run(
                [
                    executable,
                    "--headless=new",
                    "--disable-background-networking",
                    "--disable-component-update",
                    "--disable-extensions",
                    "--disable-gpu",
                    "--disable-sync",
                    "--no-first-run",
                    "--no-pdf-header-footer",
                    # Wait for the inline fonts; text would be blank without them.
                    "--virtual-time-budget=5000",
                    f"--proxy-server=http://127.0.0.1:{server.server_port}",
                    # Without this, loopback addresses would skip the proxy.
                    "--proxy-bypass-list=<-loopback>",
                    # These would not use the proxy.
                    "--disable-quic",
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                    f"--user-data-dir={Path(folder) / 'browser-profile'}",
                    f"--print-to-pdf={pdf_path}",
                    server.page_url,
                ],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=timeout,
            )
            # A browser also prints its own error pages.
            if (
                result.returncode != 0
                or not server.page_served
                or not pdf_path.is_file()
            ):
                return None
            pdf = pdf_path.read_bytes()
            return pdf if pdf.startswith(b"%PDF") else None
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        server.shutdown()
        server.server_close()
