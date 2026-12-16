# SPDX-License-Identifier: Elastic-2.0
# Copyright (c) 2026 ClaymoreLab

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from novelvideo import newapi_provisioner as provisioner


class _RefusedClient:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url):
        raise httpx.ConnectError("connection refused")


def test_loopback_connect_error_fails_fast(monkeypatch):
    cfg = SimpleNamespace(
        admin_base_url="http://127.0.0.1:3000", init_timeout_ms=120000
    )
    monkeypatch.setattr(provisioner.httpx, "Client", lambda timeout: _RefusedClient())
    monkeypatch.setattr(
        provisioner.time,
        "sleep",
        lambda seconds: pytest.fail("loopback 连接失败不应继续轮询"),
    )

    with pytest.raises(RuntimeError, match="管理端不可达") as raised:
        provisioner.wait_for_newapi(cfg)
    assert "127.0.0.1:3000" in str(raised.value)


def test_remote_connect_error_still_retries(monkeypatch):
    cfg = SimpleNamespace(
        admin_base_url="http://newapi.example.com", init_timeout_ms=1
    )
    monkeypatch.setattr(provisioner.httpx, "Client", lambda timeout: _RefusedClient())
    monkeypatch.setattr(provisioner.time, "sleep", lambda seconds: None)

    with pytest.raises(RuntimeError, match="NewAPI not ready"):
        provisioner.wait_for_newapi(cfg)
