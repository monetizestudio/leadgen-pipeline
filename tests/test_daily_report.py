from pipeline import daily_report as dr


def page(phone="", country="", **props):
    p = {"WhatsApp": {"type": "phone_number", "phone_number": phone},
         "Country": {"type": "select", "select": {"name": country} if country else None}}
    for k, v in props.items():
        if isinstance(v, bool):
            p[k] = {"type": "checkbox", "checkbox": v}
        elif isinstance(v, (int, float)):
            p[k] = {"type": "number", "number": v}
        elif k.startswith("Date") or k == "Last touch":
            p[k] = {"type": "date", "date": {"start": v}}
        else:
            p[k] = {"type": "select", "select": {"name": v}}
    return {"properties": p}


def test_region_from_phone():
    assert dr.region("+971501234567") == "UAE" and dr.region("0300 1234567") == "PK"
    assert dr.region("+447700900123") == "UK" and dr.region("", "Australia") == "AU"


def test_report_text(monkeypatch):
    rows = {
        "checked": [page(country="UK", **{"Had WhatsApp": True}), page(country="UAE", **{"Had WhatsApp": False})],
        "Date found": [page("+447700900123")],
        "Date contacted": [page("+923001234567"), page("+923001234568"), page("+971501234567")],
        "Last touch": [page("+923001234569", Status="Contacted", Touches=2, **{"Date contacted": "2026-12-20"}),
                       page("+923001234570", Status="Bounced")],
        "Date replied": [],
        "Queued": [page("+61412345678")],
    }

    def query(db, f=None):
        if db == dr.config.CHECKED_DB:
            return rows["checked"]
        if "or" not in str(f) and "Queued" in str(f):
            return rows["Queued"]
        prop = f["and"][1]["property"]
        return rows[prop]
    monkeypatch.setattr(dr.notion, "query", query)
    text = dr.build("2026-12-22")
    assert "checked 2 (UAE 1, UK 1); with WhatsApp 1 (UK 1)" in text
    assert "first messages 3 (PK 2, UAE 1); follow-ups 1 (PK 1)" in text
    assert "Dead numbers (not counted) 1 (PK 1)" in text and "Queue left 1 (AU 1)" in text
