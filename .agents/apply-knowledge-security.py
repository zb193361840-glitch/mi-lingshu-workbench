#!/usr/bin/env python3
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


CONFIG_PATH = Path("/etc/nginx/conf.d/ling-shu.conf")
ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE_PATH = ROOT / "knowledge-page.html"
BRIDGE_SERVICE = "html-tool-bridge.service"


def read_policy() -> str:
    source = KNOWLEDGE_PATH.read_text("utf-8")
    match = re.search(r'<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]*)"', source, re.I)
    if not match:
        raise RuntimeError("knowledge-page.html 缺少 CSP")
    return html.unescape(match.group(1))


def update_config(source: str, policy: str) -> str:
    match = re.search(r"location\s+\^~\s+/knowledge-\s*\{([^}]*)\}", source, re.S)
    if not match:
        raise RuntimeError("Nginx 配置缺少知识库静态目录规则")
    location = match.group(1)
    location = re.sub(r"^\s*add_header\s+(?:Cache-Control|X-Frame-Options|Content-Security-Policy)[^\n]*\n", "", location, flags=re.M)
    try_files = re.search(r"^\s*try_files[^\n]*\n", location, flags=re.M)
    if not try_files:
        raise RuntimeError("Nginx 知识库目录规则缺少 try_files")
    insert_at = try_files.end()
    headers = (
        '        add_header Cache-Control "no-store" always;\n'
        "        add_header X-Content-Type-Options nosniff always;\n"
        "        add_header X-Frame-Options SAMEORIGIN always;\n"
        "        add_header Referrer-Policy no-referrer always;\n"
        f'        add_header Content-Security-Policy "{policy}; frame-ancestors \'self\'" always;\n'
        '        add_header Access-Control-Allow-Origin "*" always;\n'
        "        add_header Cross-Origin-Resource-Policy cross-origin always;\n"
    )
    updated_location = location[:insert_at] + headers + location[insert_at:]
    start, end = match.span(1)
    return source[:start] + updated_location + source[end:]


def nginx_test() -> None:
    subprocess.run(["/usr/sbin/nginx", "-t"], check=True)


def main() -> int:
    if os.geteuid() != 0:
        raise SystemExit("请使用 sudo 运行此脚本")
    original = CONFIG_PATH.read_text("utf-8")
    backup = CONFIG_PATH.with_name(CONFIG_PATH.name + ".before-knowledge-security")
    if not backup.exists():
        shutil.copy2(CONFIG_PATH, backup)
    updated = update_config(original, read_policy())
    if updated != original:
        original_mode = CONFIG_PATH.stat().st_mode
        with tempfile.NamedTemporaryFile("w", dir=CONFIG_PATH.parent, prefix="ling-shu-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(updated)
        temporary.chmod(original_mode)
        os.replace(temporary, CONFIG_PATH)
        try:
            nginx_test()
        except subprocess.CalledProcessError:
            temporary = CONFIG_PATH.with_name(CONFIG_PATH.name + ".restore")
            temporary.write_text(original, "utf-8")
            os.replace(temporary, CONFIG_PATH)
            raise
    else:
        nginx_test()
    subprocess.run(["/bin/systemctl", "reload", "nginx.service"], check=True)
    print(f"Nginx 知识库安全配置已生效，备份位置：{backup}")
    print(f"Bridge 已更新；确认无活跃 Codex 任务后可执行：systemctl restart {BRIDGE_SERVICE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
