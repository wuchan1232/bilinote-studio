import json
import os
from ipaddress import ip_address, ip_network
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlsplit
from urllib.request import getproxies_environment


def _is_local_host(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _no_proxy_entry_matches(entry: str, host: str, port: Optional[int]) -> bool:
    if entry == "*":
        return True
    try:
        return ip_address(host) in ip_network(entry.strip("[]"), strict=False)
    except ValueError:
        pass  # 主机或条目不是 IP/网段，按「域名[:端口]」比较
    try:
        parts = urlsplit("//" + entry)
        name, entry_port = parts.hostname or "", parts.port
    except ValueError:
        return False
    name = name.removeprefix("*").strip(".")
    if not name or entry_port not in (None, port):
        return False
    return host == name or host.endswith("." + name)


def should_bypass_proxy(target_url: Optional[str]) -> bool:
    """目标是本机，或命中 NO_PROXY / no_proxy（两者都设时以小写为准）时返回 True。

    自行匹配是因为 httpx 与 urllib 都不认 NO_PROXY 里的网段（如 192.168.0.0/16）。
    """
    try:
        parts = urlsplit(str(target_url or "").strip())
        host = (parts.hostname or "").rstrip(".")
        port = parts.port or {"http": 80, "https": 443}.get(parts.scheme)
    except ValueError:
        return False
    if not host:
        return False
    if _is_local_host(host):
        return True
    entries = getproxies_environment().get("no", "").split(",")
    return any(_no_proxy_entry_matches(entry.strip(), host, port) for entry in entries if entry.strip())


class ProxyConfigManager:
    """全局代理配置，存 JSON 文件，支持前端动态修改。

    作用范围：LLM API + 转写 API（Groq 等）+ yt-dlp 视频下载。
    优先级：配置文件里 enabled=true 的 url > 环境变量 HTTP_PROXY/HTTPS_PROXY/ALL_PROXY。
    这样桌面端/web 用户在设置页填，docker/服务器部署用环境变量兜底。
    请求模型服务时用 get_proxy_url_for / httpx_options，本机与 NO_PROXY 命中的主机才会直连。
    """

    def __init__(self, filepath: str = "config/proxy.json"):
        self.path = Path(filepath)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _read(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            with self.path.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _write(self, data: Dict[str, Any]):
        with self.path.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def get_config(self) -> Dict[str, Any]:
        data = self._read()
        return {
            "enabled": bool(data.get("enabled", False)),
            "url": data.get("url", "") or "",
        }

    def update_config(self, enabled: bool, url: Optional[str] = None) -> Dict[str, Any]:
        data = self._read()
        data["enabled"] = bool(enabled)
        if url is not None:
            data["url"] = url.strip()
        self._write(data)
        return self.get_config()

    def get_proxy_url(self) -> Optional[str]:
        """返回当前生效的代理 URL；没有则 None。

        - 配置文件 enabled=true 且 url 非空 → 用配置的 url
        - 否则回退到环境变量（标准的 HTTP_PROXY / HTTPS_PROXY / ALL_PROXY，大小写都认）
        """
        cfg = self.get_config()
        if cfg["enabled"] and cfg["url"]:
            return cfg["url"]
        for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            val = os.environ.get(key)
            if val:
                return val
        return None

    def get_proxy_url_for(self, target_url: Optional[str]) -> Optional[str]:
        """返回访问 target_url 应走的代理；应直连或没有代理时返回 None。"""
        return None if should_bypass_proxy(target_url) else self.get_proxy_url()

    def httpx_options(self, target_url: Optional[str]) -> Dict[str, Any]:
        """返回访问 target_url 的 httpx.Client 代理参数。每个客户端单独调用一次。"""
        if should_bypass_proxy(target_url):
            import httpx
            # 只传 proxy=None 时，httpx 仍会读环境变量和 Windows 系统代理；显式给 transport 才真正直连，
            # 且不像 trust_env=False 那样连 SSL_CERT_FILE 一起忽略。
            return {"transport": httpx.HTTPTransport()}
        proxy_url = self.get_proxy_url()
        return {"proxy": proxy_url} if proxy_url else {}

    def apply_to_env(self) -> Optional[str]:
        """把当前生效的代理 URL 写进进程环境变量，返回生效的 url（无则 None）。

        为什么需要（issue #417）：huggingface_hub / requests 这类库**只认**环境变量
        HTTP_PROXY / HTTPS_PROXY / ALL_PROXY，不读我们 UI 配置文件。whisper 模型用
        snapshot_download 从 HuggingFace 拉取，如果用户只在设置页填了代理，下载根本
        不走代理 —— 就是用户说的「Docker 容器里代理没生效」。在下载前/启动时调用本
        方法，把 UI 配的代理 export 到环境变量，HF 下载就能复用同一个代理。

        大小写别名都写，覆盖不同库的读取习惯。
        """
        url = self.get_proxy_url()
        if not url:
            return None
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                    "http_proxy", "https_proxy", "all_proxy"):
            os.environ[key] = url
        return url
