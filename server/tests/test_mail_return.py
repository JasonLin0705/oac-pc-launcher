#!/usr/bin/env python3
"""Standalone test (no client, no OBB) for mail.Mail.on_return — the "Rispedisci" /
return-to-sender TODO: bounce a received letter back to its sender with money + attachments.

Run from the repo root:  python3 server/tests/test_mail_return.py
Exit 0 = all assertions passed. mail.py -> items.py read the player's OBB at import
(tables.load), so we inject fake stdlib-only modules into sys.modules first.
"""
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(HERE)
sys.path.insert(0, SERVER)

CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


# --- fake tables: just enough rows for items.py's import-time dicts -------------------
def _item_row(entry, name_id, stack=1):
    r = [0] * 30
    r[0], r[3], r[25] = entry, name_id, stack
    return r


tables = types.ModuleType("tables")
tables.load = lambda name: {
    "items": (None, [_item_row(100, 900, stack=5)]),
    "String_Item_en": (None, [[900, "Potion"]]),
    "itemdisplayinfo": (None, []),
}[name]
sys.modules["tables"] = tables

characters = types.ModuleType("characters")
characters.update = lambda cid, **kw: None
characters._load = lambda: []
sys.modules["characters"] = characters

chat = types.ModuleType("chat")
chat.ONLINE = {}
chat.messages = []
chat.system = lambda s, text: chat.messages.append(text)
sys.modules["chat"] = chat

loot = types.ModuleType("loot")
loot.money = lambda c: 0
loot.give_money = lambda s, n: None
sys.modules["loot"] = loot

import mail  # noqa: E402


class FakeSession:
    def __init__(self, hero):
        self.hero = hero
        self.sent = []

    def send(self, op, payload=b""):
        self.sent.append((op, payload))

    def ops(self):
        return [op for op, _ in self.sent]


def fresh_mailfile():
    mail.FILE = os.path.join(tempfile.mkdtemp(), "mail.json")


def test_return_to_sender():
    fresh_mailfile()
    # Bob (id 2) sent us (id 1) a letter with money and an attachment
    letter = mail.deliver(to_id=1, from_id=2, from_name="Bob", title="Hi",
                          body="take this", money=50, its=[{"entry": 100, "count": 2}])
    s = FakeSession({"id": 1, "name": "Test"})
    mail.Mail(s).on_return(letter["id"])

    check(mail.mailbox(1) == [], "the returned letter leaves our mailbox")
    back = mail.mailbox(2)
    check(len(back) == 1, "the sender receives exactly one bounced letter")
    m = back[0]
    check(m["from"] == 1 and m["from_name"] == "Test", "the bounce is addressed from us")
    check(m["money"] == 50, "the money rides back with the letter")
    check(m["items"] == [{"entry": 100, "count": 2}], "the attachment rides back too")
    check(m["title"].startswith("Returned:"), "returned letters get a clear title")
    check(0x50f in s.ops(), "the client gets a 0x50f result")


def test_missing_letter():
    fresh_mailfile()
    s = FakeSession({"id": 1, "name": "Test"})
    mail.Mail(s).on_return(99999)          # no such letter: error result, no crash
    check(0x50f in s.ops(), "a missing letter still answers the client")


def test_system_letter_cannot_return():
    fresh_mailfile()
    before = len(chat.messages)
    letter = mail.deliver(to_id=1, from_id=0, from_name="System", title="Welcome", body="hi")
    s = FakeSession({"id": 1, "name": "Test"})
    mail.Mail(s).on_return(letter["id"])
    check(mail.mailbox(1), "a system letter (no real sender) stays in the mailbox")
    check(len(chat.messages) > before, "the player is told it can't be returned")


def test_dispatch_command_3():
    """on_packet routes command 3 (assumed resend opcode) to on_return."""
    import struct
    fresh_mailfile()
    letter = mail.deliver(to_id=1, from_id=2, from_name="Bob", title="Hi", body="x", money=5)
    s = FakeSession({"id": 1, "name": "Test"})
    mail.Mail(s).on_packet(struct.pack("<III", 3, 1, letter["id"]))
    check(mail.mailbox(2), "command 3 bounced the letter back to the sender")


def main():
    for fn in (test_return_to_sender, test_missing_letter,
               test_system_letter_cannot_return, test_dispatch_command_3):
        fn()
        print(f"  ok  {fn.__name__}")
    print(f"\nPASS  {CHECKS} assertions across 4 tests")


if __name__ == "__main__":
    main()
