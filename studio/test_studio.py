import io
import sqlite3

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import data
import providers
import server


@pytest.fixture(autouse=True)
def isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "STATE", tmp_path)
    monkeypatch.setattr(providers, "config", providers.Settings())
    monkeypatch.setattr(providers, "usage", dict(calls=0, input=0, output=0, cost=0, searches=0))
    monkeypatch.setenv("SERPAPI_KEY", "")
    monkeypatch.setattr(
        providers.httpx, "post", lambda *args, **kw: pytest.fail("unexpected provider call")
    )
    monkeypatch.setattr(
        providers.httpx, "get", lambda *args, **kw: pytest.fail("unexpected web call")
    )


client = TestClient(server.app)


def post(url, **kw):
    return client.post("/api/" + url, **kw)


def test_base():
    assert len(client.get("/api/overview/0").json()) == 500
    assert post("evaluate/0").json()["verified"] == 500


def test_change():
    url = "plan/0/case_520"
    r = post(url, json=dict(budget=100, limit=10, cutoff="2026-06-04")).json()
    assert (
        r["unallocated_budget_usd"] == 40 and r["allocations_json"][0]["ad_variant_id"] == "ad_12"
    )
    assert client.get("/api/" + url).json()["unallocated_budget_usd"] == 7
    assert post(url, json=dict(budget=-1, limit=10, cutoff="2026-06-04")).status_code == 422
    assert (
        post(
            "plan/0/case_442",
            json=dict(budget=20, limit=9.5, cutoff=data.requests["case_442"]["as_of"]),
        ).json()["unallocated_budget_usd"]
        == 20
    )


def test_csv_and_history():
    b = client.get("/api/template").content
    assert post("upload", files={"file": ("bad.csv", b"junk\nx")}).status_code == 422
    assert post("upload", files={"file": ("x.csv", b)}).json()["id"] == 1
    rows = client.get("/api/rows/1/launch_1").json()
    rows[1]["failures"] = 0
    assert post("update", json=dict(label="v2", version=1, rows=rows)).json()["id"] == 2
    for i, left in [(1, 100), (2, 0)]:
        assert client.get(f"/api/plan/{i}/launch_1").json()["unallocated_budget_usd"] == left
    assert (
        post("upload", files={"file": ("export.csv", client.get("/api/export/2").content)}).json()[
            "count"
        ]
        == 1
    )
    assert post("evaluate/2").json()["verified"] == 1


def test_sqlite(tmp_path):
    db = sqlite3.connect(tmp_path / "x.db")
    db.execute(
        "create table campaigns as select 'Brand' campaign, 'a' case_id,'b' ad_id,'US' region,'2026-01-01' as_of,120 budget,80 spend,10 outcomes,1 failures,20 reviewed,10 limit_pct,50 cap"
    )
    db.commit()
    db.close()
    assert (
        post("upload", files={"file": ("file.db", (tmp_path / "x.db").read_bytes())}).json()[
            "count"
        ]
        == 1
    )
    assert post("upload", files={"file": ("broken.db", b"invalid")}).status_code == 422


def test_copilot():
    route = "copilot/0/case_520"
    assert (
        post(route, json={"text": "غير الميزانية إلى 100"}).json()["allocations"][0][
            "allocation_usd"
        ]
        == 60
    )
    assert post(route, json={"text": "show full holds"}).json()["answer"].startswith("4 full holds")
    assert post("probe").status_code == 422
    assert post("research", json=dict(text="x", online=True)).status_code == 422


def test_visual(monkeypatch, tmp_path):
    monkeypatch.setattr(providers, "LOCAL_MODEL", tmp_path / "missing.bin")
    buf = io.BytesIO()
    Image.new("RGB", (100, 60), "white").save(buf, "PNG")
    assert (
        post("creative", files={"file": ("img.png", buf.getvalue())}).json()["frames"][0][
            "brightness"
        ]
        == 255
    )
    video = next((data.BASE / "dataset/media/starbucks").glob("scheduled*.mp4"))
    result = post("creative", files={"file": ("a.mp4", video.read_bytes())}).json()
    assert len(result["frames"]) == 5
    assert result["audio"] is None
    assert "not transcribed" in result["note"]


class Reply:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def enable(*services):
    return post(
        "settings",
        json={
            **{k.lower(): "fixture-only" for k in services},
            "enabled": services,
            "confirmed_free": True,
        },
    )


def completion():
    return Reply(
        dict(
            choices=[dict(message=dict(content="mock response"))],
            usage=dict(prompt_tokens=10, completion_tokens=2),
        )
    )


def test_key_lifecycle():
    assert post("settings", json=dict(groq="fixture-only", enabled=["Groq"])).status_code == 422
    assert post("settings", json={"provider": "OpenAI"}).status_code == 422
    r = enable("Groq", "Gemini", "SerpAPI")
    assert r.status_code == 200 and "fixture-only" not in r.text
    assert all(r.json()["keys"].values())
    assert post("settings", json={"remove": ["Groq"]}).json()["keys"] == {
        "Groq": False,
        "Gemini": True,
        "SerpAPI": True,
    }
    assert (
        post("settings", json={}, headers={"Origin": "https://example.invalid"}).status_code == 403
    )


def test_auto_routes(monkeypatch):
    enable("Gemini", "Groq")
    calls = []

    def record(url, **kw):
        calls.append(kw["json"]["model"])
        return completion()

    monkeypatch.setattr(providers.httpx, "post", record)
    assert post("probe?service=Gemini").status_code == 200
    assert post("copilot/0/case_520", json=dict(text="explain", online=True)).status_code == 200
    assert calls == ["gemini-3.1-flash-lite", "openai/gpt-oss-20b", "openai/gpt-oss-120b"]
    assert client.get("/api/settings").json()["usage"]["calls"] == 3


def test_fallback(monkeypatch):
    enable("Groq", "Gemini")

    def route(url, **kw):
        if "googleapis" in url:
            raise providers.httpx.ReadTimeout("timeout")
        assert len(kw["json"]["messages"][1]["content"]) == 4
        return completion()

    monkeypatch.setattr(providers.httpx, "post", route)
    assert (
        providers.generate("frames", [dict(seconds=i, jpeg="a") for i in range(5)])
        == "mock response"
    )
    monkeypatch.setattr(providers.httpx, "post", lambda *a, **kw: Reply({}))
    result = post("copilot/0/case_520", json=dict(text="budget $100", online=True)).json()
    assert result["allocations"][0]["allocation_usd"] == 60 and result["route"][-1] == "Local rules"


@pytest.mark.parametrize("price,remaining,ok", [(0, 3, True), (1, 100, False), (0, 0, False)])
def test_free_search(monkeypatch, price, remaining, ok):
    enable("SerpAPI")

    def reply(url, **kw):
        if "account.json" in url:
            return Reply(
                dict(plan_id="free", plan_monthly_price=price, plan_searches_left=remaining)
            )
        assert ok
        return Reply(
            dict(organic_results=[dict(title="Sample result", link="https://example.org")])
        )

    monkeypatch.setattr(providers.httpx, "get", reply)
    result = post("research", json=dict(online=True, text="coffee"))
    assert result.status_code == (200 if ok else 422)
    assert "Sample result" not in client.get("/api/plan/0/case_520").text


def test_whisper(monkeypatch):
    import wave

    enable("Groq")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes(bytes(32000))

    def fake(url, **kw):
        assert url.endswith("/audio/transcriptions") and kw["files"]["file"][1].startswith(b"RIFF")
        return Reply(dict(segments=[dict(start=0, end=1, text="Hi")]))

    monkeypatch.setattr(providers.httpx, "post", fake)
    data = post("creative?cloud_audio=true", files={"file": ("audio.wav", buf.getvalue())}).json()
    assert data["audio"]["segments"][0]["text"] == "Hi"


def test_no_paid_probe():
    assert (
        post(
            "settings", json={"provider": "Gemini", "rate_out": 3, "rate_in": 2, "cap": 2}
        ).status_code
        == 422
    )
    assert post("probe").status_code == 422


def test_new_campaign_does_not_use_late_or_failed_placements():
    source = b"""campaign,case_id,ad_id,region,as_of,budget,spend,outcomes,failures,reviewed,limit_pct,cap,eligible,objective,unit_value,reported_on,copy
Bookstore,books,red,Cairo,2026-12-10,150,100,20,2,40,5,90,true,cost_per_outcome,0,2026-12-10,Read
Bookstore,books,red,Giza,2026-12-10,150,100,60,3,40,5,150,true,cost_per_outcome,0,2026-12-10,Read
Bookstore,books,blue,Cairo,2026-12-10,150,100,80,1,40,5,120,true,cost_per_outcome,0,2026-12-11,Discover"""
    rows = data.parse_upload("books.csv", source)["books"]
    original = data.sandbox(rows)
    assert original["unallocated_budget_usd"] == 60
    assert original["allocations_json"][0]["scope"]["scope_id"] == "Cairo"
    assert original["decision_metrics_json"][2]["qualifying_outcomes"] is None
    strict = data.sandbox(rows, data.Scenario(budget=150, limit=4, cutoff="2026-12-10"))
    assert not strict["allocations_json"]
    later = data.sandbox(rows, data.Scenario(budget=150, limit=5, cutoff="2026-12-11"))
    assert [x["allocation_usd"] for x in later["allocations_json"]] == [120, 30]
    assert not any(plan["issues"] for plan in (original, strict, later))
