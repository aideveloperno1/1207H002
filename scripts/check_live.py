"""Smoke-test a running service using an ephemeral account and synthetic PDFs."""

import argparse
import io
import sys
import time
from uuid import uuid4

import requests
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def sample_pdf(text):
    writer = PdfWriter()
    page = writer.add_blank_page(600, 800)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 11 Tf 10 700 Td ({text}) Tj ET".encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def main(base_url):
    client = requests.Session()
    client.trust_env = False
    client.headers["X-Service03"] = "1"

    def api(method, path, **kw):
        response = client.request(
            method, base_url.rstrip("/") + "/api/" + path, timeout=(15, 300), **kw
        )
        if not response.ok:
            raise RuntimeError(
                f"{path} {response.status_code} "
                + (response.json().get("message", "") if response.headers.get("content-type", "").startswith("application/json") else response.reason)
            )
        return response.json()

    user = "check_" + uuid4().hex[:14]
    credentials = {"name": user, "password": uuid4().hex}
    api("POST", "account/register", json=credentials)
    client.headers["X-Account"] = user
    try:
        provider = api("GET", "recommendation-state")["provider"]
        api("PUT", "account/consent", json={"enabled": True, "provider": provider})
        for kind, text in [
            (
                "resume",
                "I developed smart factory manufacturing systems and analyzed semiconductor equipment data with Python and SQL.",
            ),
            (
                "portfolio",
                "I designed an MES dashboard to monitor production equipment and analyzed sensor errors on a semiconductor line.",
            ),
        ]:
            d = api(
                "POST",
                "account/experience-documents",
                data={"kind": kind},
                files={"file": ("sample.pdf", sample_pdf(text), "application/pdf")},
            )
            doc = "account/experience-documents/" + d["id"]
            d = api(
                "POST",
                doc + "/organize",
                json={"version": d["version"], "useAI": False},
            )
            api(
                "PUT",
                doc,
                json={
                    "version": d["version"],
                    "chunks": [
                        {k: c[k] for k in ("id", "text", "kind", "enabled")}
                        for c in d["chunks"]
                    ],
                },
            )
        api(
            "PUT",
            "account/origin",
            json={"origin": "서울 중구 세종대로 110", "lat": 37.5663, "lng": 126.9779},
        )
        api("POST", "account/logout")
        api("POST", "account/login", json=credentials)
        assert api("GET", "account")["origin"] == "서울 중구 세종대로 110"
        print("Registration, document upload, login and saved origin verified.", flush=True)
        for attempt in range(3):
            current = api("GET", "recommendation-state")
            rid = api(
                "POST",
                "recommendation-runs",
                json={"mode": "first", "expectedVersion": current["version"]},
                headers={"Idempotency-Key": uuid4().hex},
            )["runId"]
            for _ in range(105):
                run = api("GET", "recommendation-runs/" + rid)
                if run["status"] != "running":
                    break
                time.sleep(2)
            if run["status"] != "continue":
                break
        print("recommendation:", run["status"], run.get("message", ""), flush=True)
        if run["status"] != "done":
            return 1
        report = api("GET", "reports/" + run["reportId"])
        assert report["posting"].startswith("work24_general:") and report["postingVersion"]
        print(
            "Neon catalog:",
            report["company"],
            report["title"],
            "role:",
            report["role"],
            flush=True,
        )
        if not report["destination"] and report["places"]:
            p = report["places"][0]
            report = api(
                "PATCH",
                "reports/" + report["id"] + "/destination",
                json={
                    "revision": report["revision"],
                    "point": {k: p[k] for k in ("lat", "lng", "address", "name")},
                },
            )
        sid = api("PUT", "reports/" + report["id"] + "/bookmark")["savedId"]
        for _ in range(50):
            saved = api("GET", "saved/" + sid)
            if all(s["status"] != "loading" for s in saved["sections"].values()):
                break
            time.sleep(2)
        print(
            "saved sections:",
            {k: s["status"] for k, s in saved["sections"].items()},
            flush=True,
        )
        return 0
    finally:
        api("DELETE", "account")
        client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8003")
    sys.exit(main(parser.parse_args().base_url))
