"""Message exports become threads in time order, each message tied to its row; call logs and messages get a
who-contacts-whom table. Counts and order only."""
from datasets.synthetic import small_records as sr
from engines.records import conversations as cv
from engines.records.tables import profile
from tests.conftest import drain, new_case, upload

API = "/api/v1"


def test_engine_reads_both_layouts_and_keeps_rows():
    t = profile("e#1", "EV-1 chats.csv", sr.CHAT_COLS, sr.chat_rows())
    th = cv.read(t)
    assert [x.key for x in th] == ["chat 1", "chat 2"] and th[0].participants == ["+15550142 Dana Whitlock", "+15550700 Owner"]
    # time order comes from "Timestamp" (date + separate time of day), not "Start Time", and not from file order
    assert [m.row for m in th[0].messages] == [3, 1, 2, 4] and str(th[0].messages[0].when) == "2026-03-03 21:01:00"
    assert th[0].messages[0].when_written == "3/3/2026 9:01:00 PM(UTC-5)"                      # as written, zone suffix kept
    f = th[0].facts()
    assert f["marked_deleted"] == 1 and f["apps"] == ["WhatsApp"] and f["first"] == "2026-03-03 21:01:00" and f["last"] == "2026-03-04 07:15:00"
    assert th[0].messages[0].text == "bring the Elm contract tomorrow"                        # the body, not the "Deleted" column
    s = cv.read(profile("e#2", "EV-2 sms.csv", sr.SMS_COLS, sr.sms_rows()))
    assert [(m.sender, m.recipient) for m in s[0].messages] == [("555-0142", cv.DEVICE), (cv.DEVICE, "555-0142")]
    assert cv.read(profile("e#3", "EV-3 ledger.csv", ["date", "vendor", "amount", "memo"], [["2026-01-01", "Elm", "10", "x"], ["2026-01-02", "Elm", "11", "y"]])) == []
    calls = cv.contact_table(profile("e#4", "EV-4 calls.csv", ["date", "from", "to", "duration_s"],
                                     [["2026-03-03 21:02", "555-0142", "555-0700", "180"], ["2026-03-03 21:40", "555-0700", "555-0142", "60"], ["2026-03-04 02:00", "555-0142", "555-0700", "10"]]))
    assert calls[0]["count"] == 3 and (calls[0]["a_to_b"], calls[0]["b_to_a"]) == (2, 1) and calls[0]["seconds"] == 250
    assert calls[0]["by_hour"][21] == 2 and calls[0]["by_hour"][2] == 1 and calls[0]["first"] == "2026-03-03 21:02:00"


def test_conversations_end_to_end(client, alice, bob):
    c = new_case(client, alice, "MSG-1", "Messages case")
    items = upload(client, alice, c["id"], list(sr.message_files().items()) + [("calls.csv", sr.files()["calls.csv"])])
    drain()
    q = {"case_id": c["id"]}
    ov = client.get(f"{API}/conversations", params=q, headers=alice).json()
    keys = {(t["filename"], t["key"]): t for t in ov["threads"]}
    assert set(keys) == {("chats.csv", "chat 1"), ("chats.csv", "chat 2"), ("sms.csv", "555-0142 / this device"), ("sms.csv", "555-0999 / this device")}
    chat = keys[("chats.csv", "chat 1")]
    assert chat["messages"] == 4 and chat["marked_deleted"] == 1 and chat["evidence_number"] == items[0]["evidence_number"]
    assert not set(chat) & {"score", "rank", "risk"} and "says nothing about any person" in ov["order"]
    kinds = {t["filename"]: t for t in ov["contact_tables"]}
    assert kinds["calls.csv"]["kind"] == "calls" and kinds["calls.csv"]["pairs"][0]["count"] >= 1 and kinds["chats.csv"]["kind"] == "messages"

    th = client.get(f"{API}/conversations/thread", params={**q, "table": chat["table_ref"], "key": "chat 1"}, headers=alice).json()
    assert [m["row"] for m in th["items"]] == [3, 1, 2, 4] and th["items"][0]["marked_deleted"] is True
    assert all(m["evidence_id"] == items[0]["id"] and m["when_written"] for m in th["items"])
    found = client.get(f"{API}/conversations/thread", params={**q, "table": chat["table_ref"], "key": "chat 1", "q": "elm CONTRACT"}, headers=alice).json()
    assert found["matching"] == 1 and found["items"][0]["row"] == 3 and found["messages"] == 4
    assert client.get(f"{API}/conversations/thread", params={**q, "table": chat["table_ref"], "key": "chat 9"}, headers=alice).status_code == 404
    # another organisation's user sees nothing
    assert client.get(f"{API}/conversations", params=q, headers=bob).status_code == 404
    assert client.get(f"{API}/conversations/thread", params={**q, "table": chat["table_ref"], "key": "chat 1"}, headers=bob).status_code == 404
