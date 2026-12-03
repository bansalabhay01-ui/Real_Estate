"""The sales team adding, reading, changing and deleting records from the dashboard."""

import json
import random
import uuid
from datetime import timedelta

import pytest

from app.db import SessionLocal
from app.models import Feedback, Home, Lead, Score, SiteVisit, Visitor
from app.utils import today_ist

BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"}
CONTEXT = {"webdriver": False, "languages": 3, "timezone": "Asia/Kolkata", "screen": "1920x1080", "viewport": "1536x730", "hardware_concurrency": 8}


def phone() -> str:
    return "98" + str(random.randint(10_000_000, 99_999_999))


def browse(client, visitor_id=None, path="/property/PUN-002"):
    visitor_id = visitor_id or str(uuid.uuid4())
    batch = {"visitor_id": visitor_id, "session_id": str(uuid.uuid4()), "context": CONTEXT, "events": [{"type": "page_view", "ts": 1, "path": path}]}
    assert client.post("/events", content=json.dumps(batch), headers={"Content-Type": "text/plain", **BROWSER}).status_code == 200
    return visitor_id


def enquire(client, visitor_id=None, **fields):
    body = {"visitor_id": visitor_id, "listing_id": "PUN-002", "name": "Asha Rao", "phone": phone(), "consent": True, "form_fill_ms": 30_000, **fields}
    response = client.post("/leads", json=body, headers=BROWSER)
    assert response.status_code == 201
    return response.json()["lead_id"]


def by_hand(client, **fields):
    body = {"name": "Meera Iyer", "phone": phone(), "consent": True, **fields}
    return client.post("/leads/manual", json=body)


def label_of(client, visitor_id):
    return client.get(f"/visitors/{visitor_id}").json()["visitor"]["label"]


def in_days(days: int) -> str:
    return (today_ist() + timedelta(days=days)).isoformat()


# ---------------------------------------------------------------- enquiries: create


def test_sales_can_add_a_walk_in(client):
    number = phone()
    response = by_hand(client, phone=number, email="meera.iyer@gmail.com", listing_id="pun-002", message="Walked into the Wagholi site office.")
    assert response.status_code == 201
    lead = response.json()
    assert (lead["name"], lead["phone"], lead["listing_id"], lead["source"], lead["status"], lead["consent"]) == ("Meera Iyer", number, "PUN-002", "sales", "new", True)
    assert lead["visitor_id"].startswith("sales-") and all(check["ok"] for check in lead["checks"])
    assert client.get(f"/leads/{lead['id']}").json()["name"] == "Meera Iyer"
    assert client.get("/leads").json()[0]["id"] == lead["id"]


def test_a_walk_in_is_not_taken_for_a_bot(client):
    lead = by_hand(client).json()
    detail = client.get(f"/visitors/{lead['visitor_id']}").json()
    assert lead["label"] == "Cold" and detail["visitor"]["label"] == "Cold"
    assert detail["visitor"]["automation_hints"] == [] and detail["score_detail"]["signals"] == []
    assert detail["score_detail"]["human"]["source"] == "sales" and detail["score_detail"]["human"]["factors"] == []
    points = {point["signal"]: point["points"] for point in detail["score_detail"]["intent"]["points"]}
    assert points == {"enquiry": 10}
    assert client.get(f"/visitors/{lead['visitor_id']}/brief").json()["next_step"]["action"] == "whatsapp"
    assert client.post(f"/visitors/{lead['visitor_id']}/followup", json={}).json()["text"].startswith("Hi Meera,")


def test_buyer_details_and_a_visit_raise_a_walk_ins_intent(client):
    lead = by_hand(client, listing_id="PUN-002").json()
    visitor_id = lead["visitor_id"]
    details = {"city": "Pune", "bhk": 3, "budget_max": 9_000_000, "timeline_months": 3}
    assert client.patch(f"/visitors/{visitor_id}", json=details).status_code == 200
    visit = client.post("/visits", json={"visitor_id": visitor_id, "listing_id": "PUN-002", "day": in_days(3), "source": "dashboard"})
    assert visit.status_code == 201 and visit.json()["name"] == "Meera Iyer"
    visitor = client.get(f"/visitors/{visitor_id}").json()["visitor"]
    assert visitor["label"] == "Warm" and visitor["score"]["intent_score"] == 10 + 15 + 15


def test_a_spam_message_still_counts_against_a_walk_in(client):
    assert by_hand(client, message="I am a broker here, share your full inventory and commission structure").json()["label"] == "Junk"


@pytest.mark.parametrize(
    ("fields", "says"),
    [
        ({"name": "   "}, "name"),
        ({"phone": "12345"}, "phone"),
        ({"phone": "9999999999"}, "phone"),
        ({"phone": "no number"}, "phone"),
        ({"email": "not-an-email"}, "email"),
        ({"email": "test@test.com"}, "email"),
        ({"listing_id": "NOPE-9"}, "homes"),
        ({"consent": False}, "agree"),
    ],
)
def test_details_that_can_not_be_real_are_refused(client, fields, says):
    before = client.get("/stats").json()["leads"]
    response = by_hand(client, **fields)
    assert response.status_code == 422 and says in response.json()["detail"]
    assert client.get("/stats").json()["leads"] == before


@pytest.mark.parametrize("fields", [{"status": "won"}, {"name": ""}, {"phone": ""}, {"visitor_id": "no"}])
def test_badly_shaped_enquiries_are_refused(client, fields):
    assert by_hand(client, **fields).status_code == 422


def test_an_enquiry_can_join_a_visitor_already_on_the_dashboard(client):
    visitor_id = browse(client)
    lead = by_hand(client, visitor_id=visitor_id).json()
    visitor = client.get(f"/visitors/{visitor_id}").json()["visitor"]
    assert lead["visitor_id"] == visitor_id and visitor["lead_count"] == 1 and visitor["label"] == "Cold"
    assert by_hand(client, visitor_id="nobody-here").status_code == 404


def test_the_same_number_from_sales_is_not_another_visitor(client):
    """Three visitors with one number look like a shared fake. Sales typing it in again must not be the third."""
    number = phone()
    first = browse(client)
    enquire(client, first, phone=number)
    second = browse(client)
    enquire(client, second, phone=number)
    for _ in range(3):
        by_hand(client, phone=number)
    codes = {signal["code"] for signal in client.get(f"/visitors/{first}").json()["score_detail"]["signals"]}
    assert "shared_phone" not in codes


# ---------------------------------------------------------------- enquiries: read


def test_enquiries_can_be_searched(client):
    number = "97" + str(random.randint(10_000_000, 99_999_999))
    lead = by_hand(client, name="Farhan Qureshi", phone=f"+91 {number[:5]} {number[5:]}", email="farhan.q@gmail.com", listing_id="NOI-002").json()
    for q in ("farhan", "QURESHI", "farhan.q@", number[2:9], f"{number[:5]} {number[5:]}", "noi-002"):
        assert lead["id"] in {row["id"] for row in client.get("/leads", params={"q": q, "limit": 500}).json()}, q
    for q in ("nobody by this name", "%%%", "___________", "0000000000000"):
        assert client.get("/leads", params={"q": q}).json() == [], q
    assert len(client.get("/leads", params={"q": "  ", "limit": 3}).json()) == 3  # nothing typed: everyone


def test_enquiries_come_in_pages(client):
    for _ in range(3):
        by_hand(client)
    everything = [row["id"] for row in client.get("/leads", params={"limit": 4}).json()]
    assert [row["id"] for row in client.get("/leads", params={"limit": 2, "offset": 2}).json()] == everything[2:4]


# ---------------------------------------------------------------- enquiries: change


def test_an_enquiry_can_be_corrected(client):
    lead_id = enquire(client, browse(client), message="Call me", email="asha.rao@gmail.com")
    number = phone()
    changed = client.patch(f"/leads/{lead_id}", json={"name": " Asha R Rao ", "phone": number, "listing_id": "PUN-003", "status": "contacted"}).json()
    assert (changed["name"], changed["phone"], changed["listing_id"], changed["status"]) == ("Asha R Rao", number, "PUN-003", "contacted")
    assert changed["message"] == "Call me" and changed["email"] == "asha.rao@gmail.com"  # what wasn't sent stays
    cleared = client.patch(f"/leads/{lead_id}", json={"email": None, "message": None, "listing_id": None}).json()
    assert cleared["email"] is None and cleared["message"] is None and cleared["listing_id"] is None and cleared["name"] == "Asha R Rao"
    assert client.get(f"/leads/{lead_id}").json() == {**cleared, "label": client.get(f"/leads/{lead_id}").json()["label"]}


def test_correcting_a_wrong_number_lifts_the_junk_label(client):
    visitor_id = browse(client)
    lead_id = enquire(client, visitor_id, phone="9999999999")
    assert label_of(client, visitor_id) == "Junk"
    changed = client.patch(f"/leads/{lead_id}", json={"phone": phone()}).json()
    assert changed["label"] != "Junk" and label_of(client, visitor_id) == changed["label"]


def test_a_changed_number_is_no_longer_verified(client):
    number = phone()
    visitor_id = str(uuid.uuid4())
    lead = client.post("/leads", json={"visitor_id": visitor_id, "name": "Asha Rao", "phone": number, "consent": True}, headers=BROWSER).json()
    otp, lead_id = lead["otp"], lead["lead_id"]
    assert client.post(f"/leads/{lead_id}/verify", json={"token": otp["token"], "code": otp["demo_code"]}).json()["verified"]
    assert client.patch(f"/leads/{lead_id}", json={"phone": f"+91 {number[:5]}-{number[5:]}"}).json()["phone_verified"] is True  # the same number
    assert client.patch(f"/leads/{lead_id}", json={"phone": phone()}).json()["phone_verified"] is False
    assert client.post(f"/leads/{lead_id}/verify", json={"token": otp["token"], "code": otp["demo_code"]}).status_code == 403


@pytest.mark.parametrize("change", [{"name": "  "}, {"name": None}, {"phone": "123"}, {"phone": None}, {"email": "nope"}, {"listing_id": "NOPE-9"}, {"status": "won"},
                                    {"visitor_id": "someone-else"}, {"phone_verified": True}, {"consent": True}, {"otp_code": "123456"}, {"id": 7}])  # fmt: skip
def test_bad_changes_to_an_enquiry_are_refused(client, change):
    lead_id = enquire(client, browse(client))
    before = client.get(f"/leads/{lead_id}").json()
    assert client.patch(f"/leads/{lead_id}", json=change).status_code == 422
    assert client.get(f"/leads/{lead_id}").json() == before


def test_changing_or_deleting_an_unknown_enquiry(client):
    assert client.patch("/leads/99999999", json={"name": "A"}).status_code == 404
    assert client.delete("/leads/99999999").status_code == 404
    assert client.patch("/leads/0", json={"name": "A"}).status_code == 422


# ---------------------------------------------------------------- enquiries: delete


def test_deleting_an_enquiry_keeps_a_visitor_who_browsed(client):
    visitor_id = browse(client)
    lead_id = enquire(client, visitor_id)
    client.post("/visits", json={"visitor_id": visitor_id, "listing_id": "PUN-002", "day": in_days(2), "source": "dashboard"})
    client.post("/feedback", json={"lead_id": lead_id, "label": "genuine"})
    answer = client.delete(f"/leads/{lead_id}").json()
    assert answer == {"ok": True, "visitor_id": visitor_id, "visitor_removed": False}
    detail = client.get(f"/visitors/{visitor_id}").json()
    assert detail["leads"] == [] and detail["visitor"]["lead_count"] == 0 and detail["events"]
    assert detail["site_visits"][0]["lead_id"] is None and detail["site_visits"][0]["name"] is None
    assert "enquiry" not in {point["signal"] for point in detail["score_detail"]["intent"]["points"]}
    assert client.get(f"/leads/{lead_id}").status_code == 404 and client.delete(f"/leads/{lead_id}").status_code == 404


def test_a_visit_moves_to_the_buyers_other_enquiry(client):
    visitor_id = browse(client)
    kept = enquire(client, visitor_id, name="Asha Rao")
    going = enquire(client, visitor_id, name="Asha Wrong")
    visit = client.post("/visits", json={"visitor_id": visitor_id, "listing_id": "PUN-002", "day": in_days(2), "source": "dashboard"}).json()
    assert visit["lead_id"] == going
    assert client.delete(f"/leads/{going}").json()["visitor_removed"] is False
    after = client.get(f"/visitors/{visitor_id}").json()
    assert after["site_visits"][0]["lead_id"] == kept and after["site_visits"][0]["name"] == "Asha Rao" and after["visitor"]["lead_count"] == 1


def test_deleting_the_only_thing_known_about_a_buyer_removes_them(client):
    lead = by_hand(client).json()
    visitor_id = lead["visitor_id"]
    client.post("/visits", json={"visitor_id": visitor_id, "listing_id": "PUN-002", "day": in_days(2), "source": "dashboard"})
    assert client.delete(f"/leads/{lead['id']}").json()["visitor_removed"] is True
    assert client.get(f"/visitors/{visitor_id}").status_code == 404
    with SessionLocal() as db:
        for table in (Lead, SiteVisit, Score, Feedback):
            assert db.query(table).filter(table.visitor_id == visitor_id).count() == 0
        assert db.get(Visitor, visitor_id) is None


def test_open_dashboards_hear_about_every_change(client, live_feed):
    visitor_id = browse(client)
    lead_id = enquire(client, visitor_id)

    def kinds(ws, count):
        return [ws.receive_json() for _ in range(count)]

    with live_feed() as ws:
        assert ws.receive_json()["type"] == "snapshot"
        client.patch(f"/leads/{lead_id}", json={"status": "in_progress"})
        updated, visitor = kinds(ws, 2)
        assert updated["type"] == "lead_updated" and updated["lead"]["status"] == "in_progress" and visitor["type"] == "visitor_update"
        client.patch(f"/visitors/{visitor_id}", json={"bhk": 2})
        assert ws.receive_json()["visitor"]["profile"]["bhk"] == 2
        visit = client.post("/visits", json={"visitor_id": visitor_id, "listing_id": "PUN-002", "day": in_days(2), "source": "dashboard"}).json()
        assert "visit_booked" in {message["type"] for message in kinds(ws, 2)}
        client.delete(f"/visits/{visit['id']}")
        deleted = [message for message in kinds(ws, 2) if message["type"] == "visit_deleted"]
        assert deleted == [{"type": "visit_deleted", "visit_id": visit["id"], "visitor_id": visitor_id}]
        client.delete(f"/leads/{lead_id}")
        gone = kinds(ws, 2)
        assert gone[0] == {"type": "lead_deleted", "lead_id": lead_id, "visitor_id": visitor_id} and gone[1]["type"] == "visitor_update"
        by_hand(client)
        assert ws.receive_json()["type"] == "lead_created"


# ---------------------------------------------------------------- site visits


def booked(client, **fields):
    visitor_id = browse(client)
    enquire(client, visitor_id)
    body = {"visitor_id": visitor_id, "listing_id": "PUN-002", "day": in_days(3), "slot": "morning", "source": "dashboard", **fields}
    response = client.post("/visits", json=body)
    assert response.status_code == 201
    return visitor_id, response.json()


def test_a_visit_can_be_moved_and_changed(client):
    _, visit = booked(client)
    changed = client.patch(f"/visits/{visit['id']}", json={"day": in_days(5), "slot": "evening", "listing_id": "pun-003", "status": "confirmed"}).json()
    assert (changed["day"], changed["slot"], changed["listing_id"], changed["project"], changed["status"]) == (in_days(5), "evening", "PUN-003", "Indigo Greens", "confirmed")
    assert changed["name"] == "Asha Rao"


def test_a_visit_can_be_deleted(client):
    visitor_id, visit = booked(client)
    with_visit = client.get(f"/visitors/{visitor_id}").json()["visitor"]["score"]["intent_score"]
    assert client.delete(f"/visits/{visit['id']}").json() == {"ok": True}
    after = client.get(f"/visitors/{visitor_id}").json()
    assert after["site_visits"] == [] and after["visitor"]["score"]["intent_score"] == with_visit - 15
    assert client.delete(f"/visits/{visit['id']}").status_code == 404
    assert visit["id"] not in {row["id"] for row in client.get("/visits?limit=200").json()}


def test_a_visit_needs_a_buyer_with_a_number(client):
    visitor_id = browse(client)
    body = {"visitor_id": visitor_id, "listing_id": "PUN-002", "day": in_days(3), "source": "dashboard"}
    response = client.post("/visits", json=body)
    assert response.status_code == 422 and "no valid mobile number" in response.json()["detail"]
    enquire(client, visitor_id, phone="9999999999")
    assert client.post("/visits", json=body).status_code == 422


def test_visits_still_to_come_are_listed_first(client):
    _, later = booked(client, day=in_days(9))
    _, sooner = booked(client, day=in_days(1))
    _, gone = booked(client)
    assert client.patch(f"/visits/{gone['id']}", json={"day": in_days(-4), "status": "done"}).status_code == 200
    _, longer_gone = booked(client)
    assert client.patch(f"/visits/{longer_gone['id']}", json={"day": in_days(-9)}).status_code == 200
    order = [row["id"] for row in client.get("/visits?limit=200").json()]
    places = [order.index(visit["id"]) for visit in (sooner, later, gone, longer_gone)]
    assert places == sorted(places)
    assert client.get("/visits?limit=1").json()[0]["day"] >= today_ist().isoformat()


# ---------------------------------------------------------------- buyer details


def test_buyer_details_can_be_set_changed_and_cleared(client):
    visitor_id = browse(client)
    set_all = {"city": "Pune", "bhk": 3, "budget_min": 7_000_000, "budget_max": 9_000_000, "timeline_months": 4, "loan_needed": False, "purpose": "own_use", "language": "mr"}
    visitor = client.patch(f"/visitors/{visitor_id}", json=set_all).json()
    assert visitor["profile"] == set_all
    visitor = client.patch(f"/visitors/{visitor_id}", json={"bhk": 2, "budget_min": None, "loan_needed": None}).json()
    assert visitor["profile"] == {"city": "Pune", "bhk": 2, "budget_max": 9_000_000, "timeline_months": 4, "purpose": "own_use", "language": "mr"}
    assert client.get(f"/visitors/{visitor_id}").json()["visitor"]["profile"] == visitor["profile"]


def test_the_area_decides_the_city(client):
    visitor_id = browse(client)
    assert client.patch(f"/visitors/{visitor_id}", json={"locality": "wagholi"}).json()["profile"] == {"locality": "Wagholi", "city": "Pune"}
    assert client.patch(f"/visitors/{visitor_id}", json={"city": "Mumbai"}).json()["profile"] == {"city": "Mumbai"}  # Wagholi isn't there
    assert client.patch(f"/visitors/{visitor_id}", json={"locality": "Atlantis"}).status_code == 422


def test_what_sales_enters_is_what_the_assistant_knows(client):
    visitor_id = browse(client)
    client.patch(f"/visitors/{visitor_id}", json={"city": "Noida", "bhk": 3})
    answer = client.post("/chat", json={"visitor_id": visitor_id, "message": "under 2 crore"}).json()
    assert answer["profile"]["city"] == "Noida" and all(home["city"] == "Noida" for home in answer["listings"])


@pytest.mark.parametrize("change", [{"city": "Delhi"}, {"bhk": 0}, {"bhk": 9}, {"budget_max": 100}, {"budget_max": 10**12}, {"timeline_months": -1}, {"timeline_months": 99},
                                    {"purpose": "fun"}, {"language": "fr"}, {"loan_needed": "maybe"}, {"call_requested": True}, {"label": "Hot"}, {"intent_score": 100},
                                    {"budget_min": 9_000_000, "budget_max": 8_000_000}])  # fmt: skip
def test_buyer_details_that_make_no_sense_are_refused(client, change):
    visitor_id = browse(client)
    assert client.patch(f"/visitors/{visitor_id}", json=change).status_code == 422
    assert client.get(f"/visitors/{visitor_id}").json()["visitor"]["profile"] == {}


def test_buyer_details_of_an_unknown_visitor(client):
    assert client.patch("/visitors/nobody-here", json={"bhk": 2}).status_code == 404


# ---------------------------------------------------------------- verdicts


def test_a_verdict_can_be_taken_back(client):
    visitor_id = browse(client)
    lead_id = enquire(client, visitor_id)
    before = label_of(client, visitor_id)
    client.post("/feedback", json={"visitor_id": visitor_id, "label": "fake", "note": "Wrong person"})
    client.post("/feedback", json={"lead_id": lead_id, "label": "fake"})
    assert label_of(client, visitor_id) == "Junk"
    visitor = client.delete(f"/visitors/{visitor_id}/verdict").json()
    assert visitor["feedback"] is None and visitor["label"] == before
    assert client.get(f"/leads/{lead_id}").json()["verdict"] is None
    with SessionLocal() as db:
        assert db.query(Feedback).filter(Feedback.visitor_id == visitor_id).count() == 0  # training won't learn from it
    assert client.delete(f"/visitors/{visitor_id}/verdict").status_code == 200  # nothing to take back is fine
    assert client.delete("/visitors/nobody-here/verdict").status_code == 404


def test_a_walk_in_teaches_the_human_check_nothing(client):
    pytest.importorskip("sklearn")
    import importlib.util

    from app.config import REPO_DIR

    spec = importlib.util.spec_from_file_location("leadops_train_crud", REPO_DIR / "ml" / "train.py")
    trainer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(trainer)
    walk_in = by_hand(client).json()["visitor_id"]
    browsed = browse(client)
    enquire(client, browsed)
    for visitor_id in (walk_in, browsed):
        client.post("/feedback", json={"visitor_id": visitor_id, "label": "genuine"})
    taught = {record["visitor_id"] for record in trainer.trainable_verdicts(trainer.load_verdicts())}
    assert browsed in taught and walk_in not in taught


# ---------------------------------------------------------------- homes

HOME = {"project": "Marigold Terraces", "city": "Pune", "locality": "Baner", "bhk": 2, "property_type": "Apartment", "price_inr": 9_800_000, "area_sqft": 980,
        "status": "Ready to move", "floor": "4 of 12", "facing": "East", "amenities": ["Gym", " Gym ", "", "Pool"], "highlights": ["Walk to the Baner high street"],
        "tags": ["city living"], "description": "A bright 2 BHK near the Baner high street."}  # fmt: skip


@pytest.fixture
def new_home(client):
    home = client.post("/listings", json=HOME).json()
    yield home
    client.delete(f"/listings/{home['id']}")


def test_a_new_home_is_on_the_site_at_once(client, visitor, new_home):
    assert new_home["id"].startswith("PUN-") and new_home["title"] == "Marigold Terraces 2 BHK" and new_home["possession"] == "Ready"
    assert new_home["amenities"] == ["Gym", "Pool"]
    homes = visitor.get("/listings").json()
    assert homes[0]["id"] == new_home["id"]  # first on the site
    assert visitor.get(f"/listings/{new_home['id'].lower()}").json() == new_home
    assert new_home["id"] in {home["id"] for home in visitor.get("/listings", params={"city": "Pune", "bhk": 2, "max_price": 10_000_000}).json()}


def test_the_assistant_knows_a_new_home(client, visitor, new_home):
    answer = visitor.post("/chat", json={"message": "2 BHK in Baner under 1 crore"}).json()
    assert new_home["id"] in {home["id"] for home in answer["listings"]} and "Marigold Terraces" in answer["reply"]
    emi = visitor.post("/chat", json={"message": "EMI for Marigold Terraces with 20% down"}).json()
    assert emi["emi"]["listing_id"] == new_home["id"] and emi["emi"]["price_inr"] == 9_800_000
    brochure = visitor.post("/chat", json={"message": "What is the payment plan at Marigold Terraces?"}).json()
    assert "brochure doesn't cover that" in brochure["reply"]  # it has no brochure yet, and nothing is made up


def test_a_home_can_be_changed(client, visitor, new_home):
    changed = client.patch(f"/listings/{new_home['id']}", json={"price_inr": 9_200_000, "project": "Marigold Heights", "facing": None, "bhk": 3}).json()
    assert changed["price_inr"] == 9_200_000 and changed["title"] == "Marigold Heights 3 BHK" and changed["facing"] is None and changed["floor"] == "4 of 12"
    assert visitor.get(f"/listings/{new_home['id']}").json() == changed
    assert visitor.post("/chat", json={"message": "EMI for Marigold Heights"}).json()["emi"]["price_inr"] == 9_200_000
    building = client.patch(f"/listings/{new_home['id']}", json={"status": "Under construction", "possession": "Jun 2028"}).json()
    assert building["possession"] == "Jun 2028"
    assert client.patch(f"/listings/{new_home['id']}", json={"status": "Ready to move"}).json()["possession"] == "Ready"
    assert client.patch(f"/listings/{new_home['id']}", json={"status": "Under construction"}).status_code == 422


def test_a_sample_home_can_be_changed_too(client):
    before = client.get("/listings/PUN-004").json()
    assert client.patch("/listings/PUN-004", json={"price_inr": before["price_inr"] + 100_000}).json()["price_inr"] == before["price_inr"] + 100_000
    assert client.patch("/listings/PUN-004", json={"price_inr": before["price_inr"]}).json() == before


@pytest.mark.parametrize("change", [{"project": " "}, {"city": "Delhi"}, {"locality": ""}, {"bhk": 0}, {"bhk": 7}, {"price_inr": 100}, {"price_inr": -5}, {"area_sqft": 0},
                                    {"status": "Sold"}, {"property_type": "Castle"}, {"description": ""}, {"project": "x" * 200},
                                    {"status": "Under construction", "possession": "Ready"}])  # fmt: skip
def test_homes_that_make_no_sense_are_refused(client, change):
    before = len(client.get("/listings").json())
    assert client.post("/listings", json={**HOME, **change}).status_code == 422
    assert len(client.get("/listings").json()) == before


def test_a_home_keeps_its_city_and_unknown_fields_are_reported(client, new_home):
    for change in ({"city": "Mumbai"}, {"id": "PUN-999"}, {"price": 5}):
        assert client.patch(f"/listings/{new_home['id']}", json=change).status_code == 422


def test_a_removed_home_is_off_the_site_and_its_id_is_never_used_again(client, visitor):
    first = client.post("/listings", json=HOME).json()["id"]
    assert client.delete(f"/listings/{first}").json() == {"ok": True}
    assert visitor.get(f"/listings/{first}").status_code == 404 and first not in {home["id"] for home in visitor.get("/listings").json()}
    assert client.delete(f"/listings/{first}").status_code == 404 and client.patch(f"/listings/{first}", json={"bhk": 2}).status_code == 404
    assert "Marigold Terraces" not in visitor.post("/chat", json={"message": "2 BHK in Pune under 1 crore"}).json()["reply"]
    second = client.post("/listings", json=HOME).json()["id"]
    assert second != first and int(second[4:]) > int(first[4:])
    client.delete(f"/listings/{second}")


def test_a_home_with_visits_to_come_can_not_be_removed(client, new_home):
    visitor_id = browse(client)
    enquire(client, visitor_id)
    visit = client.post("/visits", json={"visitor_id": visitor_id, "listing_id": new_home["id"], "day": in_days(3), "source": "dashboard"}).json()
    refused = client.delete(f"/listings/{new_home['id']}")
    assert refused.status_code == 409 and "1 site visit is still booked" in refused.json()["detail"]
    client.patch(f"/visits/{visit['id']}", json={"status": "cancelled"})
    assert client.delete(f"/listings/{new_home['id']}").status_code == 200
    shown = next(row for row in client.get(f"/visitors/{visitor_id}").json()["site_visits"] if row["id"] == visit["id"])
    assert shown["project"] == "Marigold Terraces"  # the record still knows its name
    assert client.get(f"/visitors/{visitor_id}/brief").status_code == 200
    assert client.post("/visits", json={"visitor_id": visitor_id, "listing_id": new_home["id"], "day": in_days(4), "source": "dashboard"}).status_code == 404


def test_removed_homes_stay_removed_after_a_restart(client):
    from app.listings import all_listings, open_catalogue

    home_id = client.post("/listings", json=HOME).json()["id"]
    client.delete(f"/listings/{home_id}")
    with SessionLocal() as db:
        assert db.get(Home, home_id).removed
    open_catalogue()  # what a restart does
    assert home_id not in {home.id for home in all_listings()} and len(all_listings()) == 18
    assert [home.id for home in all_listings()][:4] == ["PUN-001", "PUN-002", "PUN-003", "PUN-004"]


@pytest.mark.parametrize(("method", "path", "body"), [("POST", "/listings", HOME), ("PATCH", "/listings/PUN-001", {"price_inr": 500_000}), ("DELETE", "/listings/PUN-001", None),
                                                      ("POST", "/leads/manual", {"name": "A", "phone": "9822012345", "consent": True})])  # fmt: skip
def test_a_visitor_can_not_change_anything(client, visitor, method, path, body):
    before = client.get("/listings").json()
    assert visitor.request(method, path, json=body).status_code == 401
    assert visitor.request(method, path, json=body, headers={"X-LeadOps-Passcode": "wrong"}).status_code == 401
    assert client.get("/listings").json() == before
