"""Deterministic polish pass over upstream ``flask dummy-data`` output for
SimpleLogin. Run INSIDE the app container (docker cp + docker exec) right
after ``flask dummy-data`` on an empty database.

Why this exists: upstream app/fake_data.py is realistic in structure but not
deterministic or consistently named:

- it creates one fully random alias (``random_words(2,3)@sl.lan``);
- several aliases carry generic names (``e0@sl.lan``, ``cd_0@ab.cd`` ...);
- timestamps come from ``arrow.now()`` so every reset shows a different
  activity/billing history.

This script renames the generic/random aliases to stable, realistic service
aliases (theme: John Wick's personal SimpleLogin account on custom domain
ab.cd), adds fixed notes, pins one banking alias, adds a verified work
mailbox, freezes display timestamps, and prints a sha256 fingerprint over the
stable facts so reset+seed reproducibility can be compared across runs.

Deterministic by construction: no randomness, no wall-clock reads (except
premium end dates that must stay in the future, see KEEP_RELATIVE notes).
"""

import hashlib
import json
import sys

import arrow

from app.config import FIRST_ALIAS_DOMAIN
from app.db import Session
from app.models import Alias, CustomDomain, Mailbox, User
from server import create_light_app

ADMIN_EMAIL = "john@wick.com"
WORK_MAILBOX = "john.wick@continental.com"
CUSTOM_DOMAIN = "ab.cd"

# cd_{i}@ab.cd -> name@ab.cd (26 entries, i = 0..25)
CD_ALIASES = [
    "netflix",
    "spotify",
    "amazon",
    "ebay",
    "paypal",
    "banking",
    "github",
    "linkedin",
    "twitter",
    "reddit",
    "instagram",
    "youtube",
    "twitch",
    "steam",
    "playstation",
    "booking",
    "airbnb",
    "uber",
    "grubhub",
    "doordash",
    "walmart",
    "costco",
    "ikea",
    "home-depot",
    "pottery-class",
    "dentist",
]

# e0/e1/e2 were created on the public domain; keep them there.
PUBLIC_ALIASES = {
    "e0": "gaming-forum",  # stays disabled (fake_data disables i%5==0)
    "e1": "car-parts",
    "e2": "guitar-shop",
}

# The one remaining @<public domain> alias of john that is neither a renamed
# e* alias nor his newsletter alias is the random one from
# Alias.create_new_random (used for the bounced-contact demo).
RANDOM_ALIAS = "google-play"

NOTES = {
    "google-play@sl.lan": "Android app store signups",
    "gaming-forum@sl.lan": "Old forum account, no longer used",
    "banking@ab.cd": "Primary bank and tax correspondence",
    "netflix@ab.cd": "Family streaming account",
    "amazon@ab.cd": "Prime shopping orders",
    "pottery-class@ab.cd": "Tuesday evening course at the community studio",
    "first@ab.cd": "Continental Hotel invoices",
    "second@ab.cd": "Hotel loyalty newsletter",
}

PINNED = ["banking@ab.cd"]

# Frozen display timestamps (UTC). Premium end dates (ManualSubscription,
# CoinbaseSubscription, PartnerSubscription) are deliberately left relative
# to `now` because User.is_premium() compares them against arrow.now(); they
# are not part of any stable assertion.
T_ALIAS_BASE = arrow.get("2026-11-01T09:00:00+00:00")
T_CONTACT_BOUNCE = arrow.get("2026-11-03T10:00:00+00:00")
T_LOG_BOUNCE = arrow.get("2026-11-03T10:15:00+00:00")
T_CONTACT_FORWARD = arrow.get("2026-11-08T14:00:00+00:00")
T_LOG_FORWARD = arrow.get("2026-11-08T14:30:00+00:00")
T_NOTIF_BASE = arrow.get("2026-11-05T08:00:00+00:00")
T_SUB_EVENT = arrow.get("2026-10-15T12:00:00+00:00")
# Subscription.is_active() compares next_bill_date against arrow.now()
# (minus a grace period), so this must stay far in the future or john would
# silently lose premium status once the wall clock passes it. 2099-12-31
# keeps the premium plan alive forever while remaining a stable visible value.
SUB_NEXT_BILL_DATE = arrow.get("2099-12-31").date()
T_USER_CREATED = {
    "john@wick.com": arrow.get("2026-10-01T09:00:00+00:00"),
    "winston@continental.com": arrow.get("2026-10-05T11:00:00+00:00"),
    "test@proton.me": arrow.get("2026-10-06T10:00:00+00:00"),
    "test2@proton.me": arrow.get("2026-10-07T10:00:00+00:00"),
}


def die(msg: str) -> None:
    print(f"seed_polish: FATAL: {msg}", file=sys.stderr)
    sys.exit(1)


def rename(alias: Alias, new_email: str) -> None:
    old = alias.email
    alias.email = new_email
    print(f"  rename {old} -> {new_email}")


def polish() -> None:
    user = User.get_by(email=ADMIN_EMAIL)
    if not user:
        die(f"expected {ADMIN_EMAIL} from flask dummy-data")
    cd = CustomDomain.get_by(domain=CUSTOM_DOMAIN)
    if not cd:
        die(f"expected custom domain {CUSTOM_DOMAIN}")

    # User.create gives every non-partner user an auto "first alias"
    # simplelogin-newsletter.<random>@<public domain> with a random suffix;
    # rename them to stable per-user names (john gets the bare name).
    for a in Alias.filter().all():
        local, _, domain = a.email.partition("@")
        if domain == FIRST_ALIAS_DOMAIN and local.startswith("simplelogin-newsletter."):
            owner = User.get(a.user_id)
            if owner.email == ADMIN_EMAIL:
                rename(a, f"simplelogin-newsletter@{FIRST_ALIAS_DOMAIN}")
            else:
                owner_local = owner.email.partition("@")[0]
                rename(
                    a,
                    f"simplelogin-newsletter.{owner_local}@{FIRST_ALIAS_DOMAIN}",
                )

    aliases = {}
    for a in Alias.filter(Alias.user_id == user.id).all():
        local, _, domain = a.email.partition("@")
        aliases[a.email] = a
        if domain == CUSTOM_DOMAIN and local.startswith("cd_"):
            try:
                idx = int(local[len("cd_"):])
            except ValueError:
                die(f"unexpected cd_ alias {a.email}")
            if not 0 <= idx < len(CD_ALIASES):
                die(f"cd_ index out of range for {a.email}")
            rename(a, f"{CD_ALIASES[idx]}@{CUSTOM_DOMAIN}")
            a.custom_domain_id = cd.id

    for old_local, new_local in PUBLIC_ALIASES.items():
        a = aliases.get(f"{old_local}@{FIRST_ALIAS_DOMAIN}")
        if not a:
            die(f"expected alias {old_local}@{FIRST_ALIAS_DOMAIN} from dummy-data")
        rename(a, f"{new_local}@{FIRST_ALIAS_DOMAIN}")

    # The one remaining @<public domain> alias of john that is not a renamed
    # e* alias and not his newsletter alias is the random one created by
    # Alias.create_new_random (used for the bounced-contact demo).
    stable_locals = set(PUBLIC_ALIASES.values()) | {"simplelogin-newsletter"}
    leftovers = [
        a
        for a in Alias.filter(Alias.user_id == user.id).all()
        if a.email.endswith(f"@{FIRST_ALIAS_DOMAIN}")
        and a.email.partition("@")[0] not in stable_locals
    ]
    if len(leftovers) != 1:
        die(
            f"expected exactly 1 random alias on {FIRST_ALIAS_DOMAIN}, "
            f"found {len(leftovers)}: {[a.email for a in leftovers]}"
        )
    rename(leftovers[0], f"{RANDOM_ALIAS}@{FIRST_ALIAS_DOMAIN}")

    # Notes + pinning.
    for a in Alias.filter(Alias.user_id == user.id).all():
        if a.email in NOTES:
            a.note = NOTES[a.email]
        a.pinned = a.email in PINNED

    # Deterministic activity/billing timestamps.
    ordered = sorted(a.email for a in Alias.filter(Alias.user_id == user.id).all())
    if len(ordered) != 36:
        die(f"expected 36 aliases for {ADMIN_EMAIL}, found {len(ordered)}")
    for i, email in enumerate(ordered):
        Alias.get_by(email=email).created_at = T_ALIAS_BASE.shift(minutes=7 * i)

    from app.models import EmailLog, Notification

    for log in EmailLog.filter_by(user_id=user.id).all():
        log.created_at = T_LOG_BOUNCE if log.bounced else T_LOG_FORWARD
        log.contact.created_at = (
            T_CONTACT_BOUNCE if log.bounced else T_CONTACT_FORWARD
        )
    for i, n in enumerate(Notification.filter_by(user_id=user.id).all()):
        n.created_at = T_NOTIF_BASE.shift(hours=6 * i)
    sub = user.get_paddle_subscription()
    if sub:
        sub.event_time = T_SUB_EVENT
        sub.next_bill_date = SUB_NEXT_BILL_DATE
    for email, created in T_USER_CREATED.items():
        u = User.get_by(email=email)
        if u:
            u.created_at = created

    # Third mailbox: John's verified work address (fake_data already gives the
    # default john@wick.com and the PGP mailbox pgp@example.org).
    if not Mailbox.get_by(email=WORK_MAILBOX):
        Mailbox.create(user_id=user.id, email=WORK_MAILBOX, verified=True)

    Session.commit()


def fingerprint() -> str:
    users_by_id = {u.id: u.email for u in User.filter().all()}
    facts = {
        "users": sorted(
            [u.email, u.name or "", bool(u.activated), bool(u.is_admin)]
            for u in User.filter().all()
        ),
        "mailboxes": sorted(
            [users_by_id[m.user_id], m.email, bool(m.verified)]
            for m in Mailbox.filter().all()
        ),
        # every alias of every user, so the digest catches any residual
        # randomness (e.g. renamed newsletter aliases of other users)
        "aliases": sorted(
            [users_by_id[a.user_id], a.email, bool(a.enabled), bool(a.pinned), a.note or ""]
            for a in Alias.filter().all()
        ),
        "custom_domains": sorted(
            [d.domain, bool(d.verified), bool(d.ownership_verified)]
            for d in CustomDomain.filter().all()
        ),
        "directories": sorted(
            [users_by_id[d.user_id], d.name] for d in user_dirs()
        ),
    }
    blob = json.dumps(facts, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def user_dirs():
    from app.models import Directory

    return Directory.filter().all()


def main() -> None:
    with create_light_app().app_context():
        if User.count() == 0:
            die("no users; run `flask dummy-data` before seed_polish.py")
        polish()
        fp = fingerprint()
        user = User.get_by(email=ADMIN_EMAIL)
        mailboxes = sorted(m.email for m in Mailbox.filter_by(user_id=user.id).all())
        print("seed_polish: stable facts")
        print(f"  admin: {ADMIN_EMAIL} (activated, admin, premium)")
        print(f"  aliases: {Alias.filter_by(user_id=user.id).count()}")
        print(f"  mailboxes: {mailboxes}")
        print(
            "  custom domains: "
            + ", ".join(sorted(d.domain for d in CustomDomain.filter().all()))
        )
        print("  directories: " + ", ".join(sorted(d.name for d in user_dirs())))
        print(f"SEED FINGERPRINT: {fp}")


if __name__ == "__main__":
    main()
