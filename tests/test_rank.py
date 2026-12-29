from pipeline import notion, rank


def lead(**k):
    return {"id": k.get("business", "x"), "business": "A Co", "name": "", "city": "", "niche": "Kitchen & Bath", "score": 9, "notes": "",
            "source": "", "website": "https://a.com", "email": "", "found": "2026-12-01", "old": (None, None, ""), **k}


def order(*leads):
    return [x[0]["business"] for x in rank.ranking(leads)]


def test_the_better_lead_comes_first():
    best = lead(business="Best", name="Sam", notes="Award-winning, luxury showroom, 20 years.")
    plain = lead(business="Plain", notes="Established firm.")
    listing = lead(business="Listing", website="https://www.yellowpages-uae.com/x-1", score=8)
    assert order(listing, plain, best) == ["Best", "Plain", "Listing"]
    assert rank.ranking([best])[0][3].startswith("fit 9 of 10, showroom, award-winning")


def test_video_wishes_in_the_notes_are_no_sign_of_quality():
    assert "high-end work" not in rank.points(lead(notes="Ideal for high-end cinematic video."))[1]
    assert "high-end work" in rank.points(lead(notes="Studio with high-end projects."))[1]


def test_people_who_gave_a_number_go_first_and_held_ones_are_left_out():
    assert order(lead(business="Search", name="Sam"), lead(business="Linked", source="LinkedIn", score=None),
                 lead(business="Held", notes="HOLD, don't message"), lead(business="TEST second phone")) == ["Linked", "Search"]


def test_cold_call_people_are_ranked_by_job_and_product():
    def pk(name, notes):
        return lead(business=name, source="Referral", score=None, niche="", website="", notes=notes)
    assert order(pk("X Media", "284 list (AGENCY): Ali, Owner."), pk("X Foods", "284 list (SALES): Ali, Sales Manager."),
                 pk("X Cosmetics", "284 list (DM): Ali, Marketing Director's Assistant."),
                 pk("X Sweets", "284 list (DM): Ali, Owner. Other: +92300."),
                 pk("X Shoes", "284 list (DM): Ali, Brand Manager.")) == ["X Sweets", "X Shoes", "X Cosmetics", "X Foods", "X Media"]


def test_second_person_at_a_company_goes_down():
    a, b = lead(id="1", business="Same Ltd", name="Sam"), lead(id="2", business="Same Ltd")
    other = lead(id="3", business="Other", score=8)
    assert [x[0]["id"] for x in rank.ranking([b, a, other])] == ["1", "3", "2"]


def test_run_writes_only_changes_and_clears_people_who_left(monkeypatch):
    def page(i, rank_no=None):
        return {"id": i, "properties": {"Business": {"type": "title", "title": [{"plain_text": i}]},
                                        "Fit score": {"type": "number", "number": 9}, "Rank": {"type": "number", "number": rank_no}}}
    wrote = []
    monkeypatch.setattr(notion, "query", lambda db, f: [page("a")] if "and" in f else [page("a", 1), page("old", 2)])
    monkeypatch.setattr(notion, "update_page", lambda i, props: wrote.append((i, props["Rank"]["number"])))
    assert rank.run() == 1 and wrote == [("a", 1), ("old", None)]
