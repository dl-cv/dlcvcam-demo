# -*- coding: utf-8 -*-
"""认证与会话管理（Cookie JWT）。"""

from __future__ import annotations

from typing import Optional

import requests

from .models import AuthInfo


DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "dlcv2026"


class AuthClient:
    """登录、登出、Token 获取。"""

    def __init__(self, base_url: str, session: requests.Session) -> None:
        self.base_url = base_url.rstrip("/")
        self._session = session

    @property
    def access_token(self) -> Optional[str]:
        """从当前 session Cookie 中读取 access_token。"""
        return self._session.cookies.get("access_token")

    def login(self, username: str = DEFAULT_USERNAME, password: str = DEFAULT_PASSWORD, timeout: float = 5.0) -> AuthInfo:
        """登录并自动保存 Cookie。

        Args:
            username: 用户名，默认为 ``admin``。
            password: 密码，默认为 ``dlcv2026``。
            timeout: 请求超时秒数。

        Returns:
            AuthInfo: 登录成功后的用户信息。

        Raises:
            requests.HTTPError: 用户名或密码错误。
            requests.RequestException: 网络不可达。
        """
        resp = self._session.post(
            f"{self.base_url}/api/auth/login",
            json={"username": username, "password": password},
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        user = data.get("user", {})
        return AuthInfo(
            success=bool(data.get("success")),
            username=str(user.get("username", "")),
            role=str(user.get("role", "")),
        )

    def logout(self, timeout: float = 5.0) -> bool:
        """登出，清除 Cookie。"""
        try:
            resp = self._session.post(f"{self.base_url}/api/auth/logout", timeout=timeout)
            resp.raise_for_status()
            return bool(resp.json().get("success"))
        except Exception:
            return False

    def me(self, timeout: float = 5.0) -> AuthInfo:
        """获取当前登录用户信息。"""
        resp = self._session.get(f"{self.base_url}/api/auth/me", timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        return AuthInfo(success=True, username=data.get("username", ""), role=data.get("role", ""))
