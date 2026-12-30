#!/usr/bin/env python3
"""
Print Bot - kho ma loi tu hoc (auto-learn store)

Chay doc lap canh Home Assistant. Chi dung thu vien chuan cua Python.
Home Assistant goi qua rest_command:
  POST   /learn            {"code": "E999", "text": "noi dung", "group_id": "..."}
  GET    /lookup?code=E999 -> {"found": true, "code": "E999", "text": "..."}
  GET    /list             -> {"count": n, "items": [{code, text, updated_at}, ...]}
  DELETE /learn?code=E999  -> xoa ma da hoc (ban cu van con trong bang history)

Bao mat tuy chon: dat bien moi truong PRINT_BOT_TOKEN, Home Assistant gui kem
header X-Token. Khong dat token thi ai trong LAN cung ghi duoc - chi nen dung
khi mang noi bo tin cay.

Du lieu: SQLite tai PRINT_DB_PATH (mac dinh /data/print_learn.db, khi chay
local thi ./print_learn.db). Moi lan ghi deu luu 1 ban vao bang history de
co the tra cuu / khoi phuc ban truoc.
"""
import csv
import io
import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import URLError, HTTPError

VN_TZ = timezone(timedelta(hours=7))

DB_PATH = os.environ.get("PRINT_DB_PATH", "./print_learn.db")
TOKEN = os.environ.get("PRINT_BOT_TOKEN", "")
PORT = int(os.environ.get("PRINT_BOT_PORT", "8765"))
IMAGE_DIR = os.environ.get("PRINT_IMAGE_DIR", "/data/images")
MAX_IMAGE_BYTES = 10 * 1024 * 1024


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS learned (
               code TEXT PRIMARY KEY,
               text TEXT NOT NULL,
               group_id TEXT DEFAULT '',
               updated_at TEXT NOT NULL
           )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS history (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               code TEXT NOT NULL,
               text TEXT NOT NULL,
               group_id TEXT DEFAULT '',
               saved_at TEXT NOT NULL,
               action TEXT NOT NULL DEFAULT 'upsert'
           )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS repair_logs (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               date_iso TEXT NOT NULL,
               device TEXT NOT NULL,
               position TEXT DEFAULT '',
               machine TEXT DEFAULT '',
               note TEXT DEFAULT '',
               group_id TEXT DEFAULT '',
               created_at TEXT NOT NULL
           )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS images (
               id TEXT PRIMARY KEY,
               filename TEXT NOT NULL,
               mime_type TEXT NOT NULL,
               size INTEGER NOT NULL,
               file_path TEXT NOT NULL,
               code TEXT DEFAULT '',
               group_id TEXT DEFAULT '',
               log_id INTEGER,
               created_at TEXT NOT NULL
           )"""
    )
    return conn


def parse_date_to_iso(raw):
    """Nhan 'dd/mm/yyyy' hoac 'yyyy-mm-dd'; rong/khong hop le -> hom nay (gio VN)."""
    raw = (raw or "").strip()
    if raw:
        for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
            try:
                return datetime.strptime(raw, fmt).date().isoformat()
            except ValueError:
                continue
    return datetime.now(VN_TZ).date().isoformat()


def iso_to_display(iso):
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%d/%m/%Y")
    except (ValueError, TypeError):
        return iso or ""


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Handler(BaseHTTPRequestHandler):
    def _json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self):
        if not TOKEN:
            return True
        return self.headers.get("X-Token", "") == TOKEN

    def _guard(self):
        if self._authorized():
            return True
        self._json(401, {"ok": False, "error": "unauthorized"})
        return False

    def do_GET(self):
        if not self._guard():
            return
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        if parsed.path == "/health":
            self._json(200, {"ok": True})
            return
        if parsed.path == "/images":
            code = (qs.get("code", [""])[0] or "").strip().upper()
            group_id = (qs.get("group_id", [""])[0] or "").strip()
            conn = db()
            sql = "SELECT id, filename, mime_type, size, code, group_id, log_id, created_at FROM images WHERE 1=1"
            args = []
            if code:
                sql += " AND code = ?"
                args.append(code)
            if group_id:
                sql += " AND group_id = ?"
                args.append(group_id)
            sql += " ORDER BY created_at DESC LIMIT 200"
            rows = conn.execute(sql, args).fetchall()
            conn.close()
            self._json(200, {"count": len(rows), "items": [
                {"id": r[0], "filename": r[1], "mime_type": r[2], "size": r[3],
                 "code": r[4], "group_id": r[5], "log_id": r[6],
                 "created_at": r[7], "url": f"/image/{r[0]}"}
                for r in rows
            ]})
            return
        if parsed.path.startswith("/image/"):
            image_id = parsed.path.rsplit("/", 1)[-1]
            conn = db()
            row = conn.execute(
                "SELECT filename, mime_type, file_path FROM images WHERE id = ?", (image_id,)
            ).fetchone()
            conn.close()
            if not row:
                self._json(404, {"ok": False, "error": "image not found"})
                return
            try:
                with open(row[2], "rb") as image_file:
                    body = image_file.read(MAX_IMAGE_BYTES + 1)
            except OSError:
                self._json(404, {"ok": False, "error": "image file missing"})
                return
            if len(body) > MAX_IMAGE_BYTES:
                self._json(500, {"ok": False, "error": "stored image exceeds size limit"})
                return
            self.send_response(200)
            self.send_header("Content-Type", row[1])
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Disposition", f'inline; filename="{row[0]}"')
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/lookup":
            code = (qs.get("code", [""])[0] or "").strip().upper()
            if not code:
                self._json(200, {"found": False, "code": "", "text": ""})
                return
            conn = db()
            row = conn.execute(
                "SELECT text, updated_at FROM learned WHERE code = ?", (code,)
            ).fetchone()
            conn.close()
            if row:
                self._json(
                    200,
                    {"found": True, "code": code, "text": row[0], "updated_at": row[1]},
                )
            else:
                self._json(200, {"found": False, "code": code, "text": ""})
            return
        if parsed.path == "/logs":
            q = (qs.get("q", [""])[0] or "").strip()
            machine = (qs.get("machine", [""])[0] or "").strip().upper()
            try:
                limit = min(max(int(qs.get("limit", ["10"])[0]), 1), 100)
            except ValueError:
                limit = 10
            sql = "SELECT id, date_iso, device, position, machine, note FROM repair_logs WHERE 1=1"
            args = []
            if q:
                sql += " AND (LOWER(device) LIKE ? OR LOWER(position) LIKE ? OR LOWER(note) LIKE ?)"
                like = f"%{q.lower()}%"
                args += [like, like, like]
            if machine:
                sql += " AND machine = ?"
                args.append(machine)
            sql += " ORDER BY date_iso DESC, id DESC LIMIT ?"
            args.append(limit)
            conn = db()
            rows = conn.execute(sql, args).fetchall()
            conn.close()
            self._json(
                200,
                {
                    "count": len(rows),
                    "items": [
                        {
                            "id": r[0],
                            "date": iso_to_display(r[1]),
                            "device": r[2],
                            "position": r[3],
                            "machine": r[4],
                            "note": r[5],
                        }
                        for r in rows
                    ],
                },
            )
            return
        if parsed.path == "/logs.csv":
            conn = db()
            rows = conn.execute(
                "SELECT date_iso, device, position, machine, note FROM repair_logs "
                "ORDER BY date_iso ASC, id ASC"
            ).fetchall()
            conn.close()
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(
                ["STT", "Tên Vật Tư", "Vị Trí Thay", "Ngày/Tháng/Năm", "Máy In", "Ghi chú"]
            )
            for i, r in enumerate(rows, 1):
                writer.writerow([i, r[1], r[2], iso_to_display(r[0]), r[3], r[4]])
            body = ("﻿" + buf.getvalue()).encode("utf-8")
            self.send_response(200)
            self.send_header(
                "Content-Type", "text/csv; charset=utf-8"
            )
            self.send_header(
                "Content-Disposition", "attachment; filename=nhat-ky-sua-chua.csv"
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/list":
            conn = db()
            rows = conn.execute(
                "SELECT code, text, updated_at FROM learned ORDER BY code"
            ).fetchall()
            conn.close()
            self._json(
                200,
                {
                    "count": len(rows),
                    "items": [
                        {"code": r[0], "text": r[1], "updated_at": r[2]} for r in rows
                    ],
                },
            )
            return
        self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if not self._guard():
            return
        parsed = urlparse(self.path)
        if parsed.path == "/image/from-url":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                self._json(400, {"ok": False, "error": "invalid json"})
                return
            image_url = str(payload.get("url", "")).strip()
            parsed_url = urlparse(image_url)
            if parsed_url.scheme != "https" or (parsed_url.hostname or "").lower() != "photo-stal-13.zdn.vn":
                self._json(400, {"ok": False, "error": "image URL host is not allowed"})
                return
            class NoRedirect(HTTPRedirectHandler):
                def redirect_request(self, req, fp, code, msg, headers, newurl):
                    return None
            try:
                request = Request(image_url, headers={"User-Agent": "PrintLearnImageFetcher/1.0", "Accept": "image/jpeg,image/png,image/gif,image/webp"})
                with build_opener(NoRedirect).open(request, timeout=15) as response:
                    content_length = response.headers.get("Content-Length")
                    if content_length and int(content_length) > MAX_IMAGE_BYTES:
                        self._json(413, {"ok": False, "error": "image exceeds 10 MB"})
                        return
                    image_data = response.read(MAX_IMAGE_BYTES + 1)
            except (HTTPError, URLError, TimeoutError, ValueError) as exc:
                self._json(502, {"ok": False, "error": f"could not fetch image: {exc}"})
                return
            if not image_data or len(image_data) > MAX_IMAGE_BYTES:
                self._json(413 if len(image_data) > MAX_IMAGE_BYTES else 400,
                           {"ok": False, "error": "image size must be between 1 byte and 10 MB"})
                return
            signatures = (
                (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
                (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
                (b"GIF87a", "image/gif", ".gif"),
                (b"GIF89a", "image/gif", ".gif"),
            )
            detected = next((item for item in signatures if image_data.startswith(item[0])), None)
            if not detected and len(image_data) >= 12 and image_data[:4] == b"RIFF" and image_data[8:12] == b"WEBP":
                detected = (b"RIFF", "image/webp", ".webp")
            if not detected:
                self._json(415, {"ok": False, "error": "URL did not return a supported image"})
                return
            _, mime_type, extension = detected
            image_id = uuid.uuid4().hex
            title = str(payload.get("title", "")).strip().replace("\r", " ").replace("\n", " ")
            raw_name = str(payload.get("filename") or title or ("zalo-image" + extension))
            filename = os.path.basename(raw_name.replace("\\", "/")).strip()[:180]
            filename = re.sub(r'[<>:"/\\\\|?*\\x00-\\x1f]', "_", filename)
            if not filename:
                filename = "zalo-image" + extension
            if not filename.lower().endswith(extension):
                filename += extension
            group_id = str(payload.get("group_id", "")).strip()
            os.makedirs(IMAGE_DIR, exist_ok=True)
            file_path = os.path.join(IMAGE_DIR, image_id + extension)
            try:
                with open(file_path + ".tmp", "xb") as image_file:
                    image_file.write(image_data)
                os.replace(file_path + ".tmp", file_path)
                conn = db()
                conn.execute(
                    "INSERT INTO images(id, filename, mime_type, size, file_path, code, group_id, log_id, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    (image_id, filename, mime_type, len(image_data), file_path, "", group_id, None, now_iso())
                )
                conn.commit()
                conn.close()
            except Exception as exc:
                for candidate in (file_path, file_path + ".tmp"):
                    try:
                        os.remove(candidate)
                    except OSError:
                        pass
                self._json(500, {"ok": False, "error": f"could not save image: {exc}"})
                return
            self._json(201, {"ok": True, "id": image_id, "filename": filename,
                             "title": title, "group_id": group_id,
                             "mime_type": mime_type, "size": len(image_data),
                             "url": f"/image/{image_id}"})
            return
        if parsed.path == "/image":
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_IMAGE_BYTES:
                self._json(413 if length > MAX_IMAGE_BYTES else 400,
                           {"ok": False, "error": "image size must be between 1 byte and 10 MB"})
                return
            image_data = self.rfile.read(length)
            signatures = (
                (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
                (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
                (b"GIF87a", "image/gif", ".gif"),
                (b"GIF89a", "image/gif", ".gif"),
            )
            detected = next((item for item in signatures if image_data.startswith(item[0])), None)
            if not detected and len(image_data) >= 12 and image_data[:4] == b"RIFF" and image_data[8:12] == b"WEBP":
                detected = (b"RIFF", "image/webp", ".webp")
            if not detected:
                self._json(415, {"ok": False, "error": "only JPEG, PNG, GIF and WebP images are supported"})
                return
            _, mime_type, extension = detected
            image_id = uuid.uuid4().hex
            filename = os.path.basename((self.headers.get("X-Image-Name", "image" + extension)).replace("\\", "/"))[:180]
            filename = filename or ("image" + extension)
            os.makedirs(IMAGE_DIR, exist_ok=True)
            file_path = os.path.join(IMAGE_DIR, image_id + extension)
            try:
                with open(file_path + ".tmp", "xb") as image_file:
                    image_file.write(image_data)
                os.replace(file_path + ".tmp", file_path)
                conn = db()
                conn.execute(
                    "INSERT INTO images(id, filename, mime_type, size, file_path, code, group_id, log_id, created_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (image_id, filename, mime_type, len(image_data), file_path,
                     (self.headers.get("X-Image-Code", "") or "").strip().upper(),
                     (self.headers.get("X-Image-Group", "") or "").strip(),
                     int(self.headers["X-Image-Log-Id"]) if self.headers.get("X-Image-Log-Id", "").isdigit() else None,
                     now_iso())
                )
                conn.commit()
                conn.close()
            except Exception as exc:
                for candidate in (file_path, file_path + ".tmp"):
                    try:
                        os.remove(candidate)
                    except OSError:
                        pass
                self._json(500, {"ok": False, "error": f"could not save image: {exc}"})
                return
            self._json(201, {"ok": True, "id": image_id, "filename": filename,
                             "mime_type": mime_type, "size": len(image_data),
                             "url": f"/image/{image_id}"})
            return
        if parsed.path == "/log":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(length) or b"{}")
            except Exception:
                self._json(400, {"ok": False, "error": "invalid json"})
                return
            device = str(data.get("device", "")).strip()
            if not device:
                self._json(400, {"ok": False, "error": "device is required"})
                return
            date_iso = parse_date_to_iso(str(data.get("date", "")))
            machine = str(data.get("machine", "")).strip().upper()
            m = re.search(r"DC\s?([1-4])", machine)
            machine = f"DC{m.group(1)}" if m else machine
            conn = db()
            cur = conn.execute(
                "INSERT INTO repair_logs(date_iso, device, position, machine, note, group_id, created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    date_iso,
                    device,
                    str(data.get("position", "")).strip(),
                    machine,
                    str(data.get("note", "")).strip(),
                    str(data.get("group_id", "")).strip(),
                    now_iso(),
                ),
            )
            conn.commit()
            new_id = cur.lastrowid
            conn.close()
            self._json(
                200,
                {"ok": True, "id": new_id, "date": iso_to_display(date_iso)},
            )
            return
        if parsed.path != "/learn":
            self._json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            self._json(400, {"ok": False, "error": "invalid json"})
            return
        code = str(data.get("code", "")).strip().upper()
        text = str(data.get("text", "")).strip()
        group_id = str(data.get("group_id", "")).strip()
        if not code or not text:
            self._json(400, {"ok": False, "error": "code and text are required"})
            return
        ts = now_iso()
        conn = db()
        conn.execute(
            "INSERT INTO learned(code, text, group_id, updated_at) VALUES(?,?,?,?) "
            "ON CONFLICT(code) DO UPDATE SET text=excluded.text, "
            "group_id=excluded.group_id, updated_at=excluded.updated_at",
            (code, text, group_id, ts),
        )
        conn.execute(
            "INSERT INTO history(code, text, group_id, saved_at, action) "
            "VALUES(?,?,?,?,'upsert')",
            (code, text, group_id, ts),
        )
        conn.commit()
        conn.close()
        self._json(200, {"ok": True, "code": code, "updated_at": ts})

    def do_DELETE(self):
        if not self._guard():
            return
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        if parsed.path == "/image":
            image_id = (qs.get("id", [""])[0] or "").strip()
            if not image_id:
                self._json(400, {"ok": False, "error": "id is required"})
                return
            conn = db()
            row = conn.execute("SELECT file_path FROM images WHERE id = ?", (image_id,)).fetchone()
            cur = conn.execute("DELETE FROM images WHERE id = ?", (image_id,))
            conn.commit()
            conn.close()
            if row:
                try:
                    os.remove(row[0])
                except OSError:
                    pass
            self._json(200, {"ok": True, "id": image_id, "deleted": bool(cur.rowcount)})
            return
        if parsed.path == "/log":
            raw_id = (qs.get("id", [""])[0] or "").strip()
            try:
                log_id = int(raw_id)
            except ValueError:
                self._json(400, {"ok": False, "error": "id must be a number"})
                return
            conn = db()
            row = conn.execute(
                "SELECT date_iso, device FROM repair_logs WHERE id = ?", (log_id,)
            ).fetchone()
            cur = conn.execute("DELETE FROM repair_logs WHERE id = ?", (log_id,))
            conn.commit()
            deleted = cur.rowcount
            conn.close()
            self._json(
                200,
                {
                    "ok": True,
                    "deleted": deleted,
                    "id": log_id,
                    "date": iso_to_display(row[0]) if row else "",
                    "device": row[1] if row else "",
                },
            )
            return
        if parsed.path == "/logs":
            date_iso = parse_date_to_iso(qs.get("date", [""])[0])
            conn = db()
            cur = conn.execute(
                "DELETE FROM repair_logs WHERE date_iso = ?", (date_iso,)
            )
            conn.commit()
            deleted = cur.rowcount
            conn.close()
            self._json(
                200,
                {"ok": True, "deleted": deleted, "date": iso_to_display(date_iso)},
            )
            return
        if parsed.path != "/learn":
            self._json(404, {"ok": False, "error": "not found"})
            return
        code = (qs.get("code", [""])[0] or "").strip().upper()
        if not code:
            self._json(400, {"ok": False, "error": "code is required"})
            return
        conn = db()
        row = conn.execute(
            "SELECT text, group_id FROM learned WHERE code = ?", (code,)
        ).fetchone()
        conn.execute("DELETE FROM learned WHERE code = ?", (code,))
        if row:
            conn.execute(
                "INSERT INTO history(code, text, group_id, saved_at, action) "
                "VALUES(?,?,?,?,'delete')",
                (code, row[0], row[1], now_iso()),
            )
        conn.commit()
        conn.close()
        self._json(200, {"ok": True, "code": code, "deleted": bool(row)})

    def log_message(self, fmt, *args):
        # Giu log ngan gon
        print("%s - %s" % (self.address_string(), fmt % args), flush=True)


if __name__ == "__main__":
    db().close()
    print(f"print-learn-server listening on :{PORT}, db={DB_PATH}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
