"""启动学习网站：python start.py，或者在 Windows 上双击 start.cmd。只有这台电脑能访问。"""
import json
import sys
import threading
import urllib.request
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "site"))
sys.dont_write_bytecode = True
import build  # noqa: E402
import runner  # noqa: E402

PORT = 8800
running = threading.Semaphore(2)          # 最多同时判两份代码


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {"": "application/octet-stream", ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
                      ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".gif": "image/gif", ".woff2": "font/woff2", ".woff": "font/woff",
                      **dict.fromkeys([".md", ".py", ".txt", ".sql", ".sh", ".cmd", ".yml", ".toml"], "text/plain; charset=utf-8")}

    def __init__(self, *args):
        super().__init__(*args, directory=str(ROOT))

    def local(self):
        """只接受本机地址，挡住别的网页借浏览器来访问这里。"""
        hosts = {f"{name}:{self.server.server_port}" for name in ("127.0.0.1", "localhost")}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or urlsplit(origin).netloc in hosts)

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        if not self.local() or any(p.startswith(".") or "~" in p for p in path.replace("\\", "/").split("/")):
            return self.send_error(404)
        if path == "/api/ping":
            return self.reply({"study": True})
        if path == "/site/catalog.js":      # 笔记改了，刷新网页就能看到新目录
            try:
                build.write()
            except (Exception, SystemExit) as e:
                print("目录没有更新：", e)
        super().do_GET()

    def do_HEAD(self):
        self.send_error(405)

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        if not self.local() or self.path != "/api/run" or self.headers.get("Content-Type") != "application/json" or not 0 < size < 200_000:
            return self.send_error(400)
        try:
            job = json.loads(self.rfile.read(size))
            with running:
                self.reply(runner.run(str(job["id"]), str(job["code"])))
        except (KeyError, ValueError, TypeError):
            self.send_error(400)

    def reply(self, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404)

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    allow_reuse_address = False             # Windows 上设为 True 会让两个程序抢同一个端口
    daemon_threads = True


def main():
    browser = "--no-browser" not in sys.argv
    url = f"http://127.0.0.1:{PORT}/"
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        try:
            ours = json.load(urllib.request.urlopen(url + "api/ping", timeout=3)).get("study")
        except Exception:
            ours = False
        if not ours:
            raise SystemExit(f"{PORT} 端口被别的程序占用了。关掉那个程序，再启动一次。")
        print("网站已经在运行：", url)
        return browser and webbrowser.open(url)
    print(f"学习网站：{url}\n学的时候别关这个窗口。关掉窗口，网站就停了。", flush=True)
    if browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
