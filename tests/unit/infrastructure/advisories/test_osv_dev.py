"""Tests for the live `osv.dev` advisory adapter.

Uses `respx` to mock `httpx.AsyncClient` so the network is never touched.
"""
from __future__ import annotations

import httpx
import pytest
import respx

from git_diff_analyzer.domain.entities.library import Ecosystem
from git_diff_analyzer.infrastructure.advisories.osv_dev import (
    OSV_URL,
    OsvDevAdvisory,
)


@pytest.fixture(autouse=True)
def _reset_warning() -> None:
    """Reset the class-level `last_warning` between tests."""
    OsvDevAdvisory.last_warning = None


def _payload(*, vulns: list[dict[str, object]]) -> dict[str, object]:
    """Build a fake osv.dev response body."""
    return {"vulns": vulns}


@respx.mock
@pytest.mark.asyncio
async def test_lookup_happy_path_extracts_advisory_ids() -> None:
    respx.post(OSV_URL).mock(
        return_value=httpx.Response(
            200,
            json=_payload(
                vulns=[
                    {
                        "id": "GHSA-xxxx-yyyy-zzzz",
                        "aliases": ["CVE-2020-1111"],
                    }
                ]
            ),
        )
    )
    adapter = OsvDevAdvisory()
    try:
        result = await adapter.lookup(
            ecosystem=Ecosystem.NPM,
            name="lodash",
            version="4.17.20",
        )
    finally:
        await adapter.aclose()

    assert result.advisory_ids == ["GHSA-xxxx-yyyy-zzzz", "CVE-2020-1111"]
    assert OsvDevAdvisory.last_warning is None


@respx.mock
@pytest.mark.asyncio
async def test_lookup_clean_library_returns_empty_advisories() -> None:
    respx.post(OSV_URL).mock(return_value=httpx.Response(200, json=_payload(vulns=[])))
    adapter = OsvDevAdvisory()
    try:
        result = await adapter.lookup(
            ecosystem=Ecosystem.PYPI,
            name="requests",
            version="2.31.0",
        )
    finally:
        await adapter.aclose()

    assert result.advisory_ids == []


@respx.mock
@pytest.mark.asyncio
async def test_lookup_429_then_200_retries_once() -> None:
    route = respx.post(OSV_URL).mock(
        side_effect=[
            httpx.Response(429, json={"error": "rate limited"}),
            httpx.Response(200, json=_payload(vulns=[{"id": "GHSA-aaaa"}])),
        ]
    )
    adapter = OsvDevAdvisory()
    try:
        result = await adapter.lookup(
            ecosystem=Ecosystem.NPM,
            name="x",
            version="1.0.0",
        )
    finally:
        await adapter.aclose()

    assert route.call_count == 2
    assert result.advisory_ids == ["GHSA-aaaa"]


@respx.mock
@pytest.mark.asyncio
async def test_lookup_persistent_5xx_returns_empty_and_warning() -> None:
    respx.post(OSV_URL).mock(
        return_value=httpx.Response(500, text="upstream boom"),
    )
    adapter = OsvDevAdvisory()
    try:
        result = await adapter.lookup(
            ecosystem=Ecosystem.NPM,
            name="x",
            version="1.0.0",
        )
    finally:
        await adapter.aclose()

    assert result.advisory_ids == []
    assert OsvDevAdvisory.last_warning is not None
    assert "unreachable" in OsvDevAdvisory.last_warning


@respx.mock
@pytest.mark.asyncio
async def test_cache_hit_avoids_second_http_call() -> None:
    route = respx.post(OSV_URL).mock(
        return_value=httpx.Response(
            200,
            json=_payload(vulns=[{"id": "GHSA-once"}]),
        )
    )
    adapter = OsvDevAdvisory()
    try:
        first = await adapter.lookup(
            ecosystem=Ecosystem.NPM, name="dup", version="1.0.0",
        )
        second = await adapter.lookup(
            ecosystem=Ecosystem.NPM, name="dup", version="1.0.0",
        )
    finally:
        await adapter.aclose()

    assert route.call_count == 1
    assert first.advisory_ids == second.advisory_ids


@respx.mock
@pytest.mark.asyncio
async def test_cache_ttl_expiry_forces_second_http_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Simulate TTL expiry by forcing the in-memory clock forward."""
    import time as _time

    real_monotonic = _time.monotonic
    base = {"value": real_monotonic()}

    def _fake_monotonic() -> float:
        return base["value"]

    monkeypatch.setattr(_time, "monotonic", _fake_monotonic)

    route = respx.post(OSV_URL).mock(
        return_value=httpx.Response(
            200,
            json=_payload(vulns=[{"id": "GHSA-ttl"}]),
        )
    )

    adapter = OsvDevAdvisory(ttl_seconds=10)
    try:
        await adapter.lookup(
            ecosystem=Ecosystem.NPM, name="dup", version="1.0.0",
        )
        # Advance the clock past the TTL.
        base["value"] = real_monotonic() + 11
        await adapter.lookup(
            ecosystem=Ecosystem.NPM, name="dup", version="1.0.0",
        )
    finally:
        await adapter.aclose()

    assert route.call_count == 2


@respx.mock
@pytest.mark.asyncio
async def test_lookup_dedupes_advisory_ids() -> None:
    respx.post(OSV_URL).mock(
        return_value=httpx.Response(
            200,
            json=_payload(
                vulns=[
                    {
                        "id": "GHSA-same",
                        "aliases": ["CVE-2020-1111", "CVE-2020-1111"],
                    }
                ]
            ),
        )
    )
    adapter = OsvDevAdvisory()
    try:
        result = await adapter.lookup(
            ecosystem=Ecosystem.NPM,
            name="x",
            version="1.0.0",
        )
    finally:
        await adapter.aclose()

    assert result.advisory_ids == ["GHSA-same", "CVE-2020-1111"]
