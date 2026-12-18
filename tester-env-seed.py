"""Idempotent deterministic product baseline seed for SimpleLogin tester-env."""
import hashlib
import json
import os

import arrow
import redis
from sqlalchemy import text

from app import config
from app.db import Session
from app.models import (
    Alias,
    AliasMailbox,
    ApiKey,
    Contact,
    CustomDomain,
    Directory,
    DirectoryMailbox,
    DomainMailbox,
    EmailLog,
    Mailbox,
    SLDomain,
    User,
)
from init_app import add_proton_partner, add_sl_domains
from server import create_light_app

SEED_PROFILE = "acme-studio"
FIXED_BASE = arrow.get("2026-12-01T08:00:00+00:00")


def ts(days: int = 0, hours: int = 0, minutes: int = 0) -> arrow.Arrow:
    return FIXED_BASE.shift(days=days, hours=hours, minutes=minutes)


def reset_mutable_state() -> None:
    r = redis.Redis.from_url(config.MEM_STORE_URI, socket_timeout=5)
    r.flushdb()

    rows = Session.execute(
        text(
            "SELECT tablename FROM pg_tables "
            "WHERE schemaname = 'public' AND tablename != 'alembic_version' "
            "ORDER BY tablename"
        )
    ).fetchall()
    tables = [row[0] for row in rows]
    if tables:
        quoted = ", ".join(f'"{t}"' for t in tables)
        Session.execute(text(f"TRUNCATE TABLE {quoted} RESTART IDENTITY CASCADE"))
        Session.commit()


def compute_fingerprint(user: User) -> str:
    aliases = (
        Alias.filter_by(user_id=user.id, delete_on=None)
        .order_by(Alias.email.asc())
        .all()
    )
    mailboxes = Mailbox.filter_by(user_id=user.id).order_by(Mailbox.email.asc()).all()
    domains = (
        CustomDomain.filter_by(user_id=user.id)
        .order_by(CustomDomain.domain.asc())
        .all()
    )
    directories = (
        Directory.filter_by(user_id=user.id).order_by(Directory.name.asc()).all()
    )
    contacts = (
        Contact.filter_by(user_id=user.id)
        .order_by(Contact.alias_id.asc(), Contact.website_email.asc())
        .all()
    )
    logs = (
        EmailLog.filter_by(user_id=user.id)
        .order_by(EmailLog.created_at.asc(), EmailLog.id.asc())
        .all()
    )
    api_keys = ApiKey.filter_by(user_id=user.id).order_by(ApiKey.name.asc()).all()

    payload = {
        "profile": SEED_PROFILE,
        "user": {
            "email": user.email,
            "name": user.name,
            "activated": user.activated,
            "is_admin": user.is_admin,
            "lifetime": user.lifetime,
            "created_at": user.created_at.isoformat(),
        },
        "mailboxes": [
            {
                "email": m.email,
                "verified": m.verified,
                "default": m.id == user.default_mailbox_id,
                "created_at": m.created_at.isoformat(),
            }
            for m in mailboxes
        ],
        "custom_domains": [
            {
                "domain": d.domain,
                "name": d.name,
                "verified": d.verified,
                "ownership_verified": d.ownership_verified,
                "catch_all": d.catch_all,
                "random_prefix_generation": d.random_prefix_generation,
                "created_at": d.created_at.isoformat(),
            }
            for d in domains
        ],
        "directories": [
            {
                "name": d.name,
                "disabled": d.disabled,
                "created_at": d.created_at.isoformat(),
            }
            for d in directories
        ],
        "aliases": [
            {
                "email": a.email,
                "name": a.name,
                "note": a.note,
                "enabled": a.enabled,
                "pinned": a.pinned,
                "mailbox": a.mailbox.email,
                "mailboxes": [m.email for m in a.mailboxes],
                "custom_domain": a.custom_domain.domain if a.custom_domain else None,
                "directory_id": a.directory_id,
                "created_at": a.created_at.isoformat(),
            }
            for a in aliases
        ],
        "contacts": [
            {
                "alias": c.alias.email,
                "website_email": c.website_email,
                "name": c.name,
                "reply_email": c.reply_email,
                "block_forward": c.block_forward,
                "created_at": c.created_at.isoformat(),
            }
            for c in contacts
        ],
        "email_logs": [
            {
                "alias": l.alias.email,
                "contact": l.contact.website_email,
                "mailbox": l.mailbox.email if l.mailbox else None,
                "is_reply": l.is_reply,
                "blocked": l.blocked,
                "bounced": l.bounced,
                "created_at": l.created_at.isoformat(),
            }
            for l in logs
        ],
        "api_keys": [
            {
                "name": k.name,
                "code": k.code,
                "times": k.times,
                "last_used": k.last_used.isoformat() if k.last_used else None,
                "created_at": k.created_at.isoformat(),
            }
            for k in api_keys
        ],
    }
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def main() -> None:
    admin_email = os.environ.get("SL_ADMIN_EMAIL", "admin@sl.lan").strip().lower()
    admin_password = os.environ.get("SL_ADMIN_PASSWORD", "Password123!")
    admin_name = os.environ.get("SL_ADMIN_NAME", "Admin User")
    email_domain = config.EMAIL_DOMAIN

    app = create_light_app()
    with app.app_context():
        reset_mutable_state()
        add_sl_domains()
        add_proton_partner()

        sl_domain = SLDomain.get_by(domain=email_domain)
        user = User.create(
            email=admin_email,
            name=admin_name,
            password=admin_password,
            activated=True,
            is_admin=True,
            lifetime=True,
            intro_shown=True,
            alternative_id="00000000-0000-4000-8000-000000000001",
            created_at=ts(0),
        )
        user.trial_end = None

        default_mb = Mailbox.get(user.default_mailbox_id)
        default_mb.created_at = ts(0)

        newsletter_alias = Alias.get(user.newsletter_alias_id)
        newsletter_alias.email = f"simplelogin-newsletter@{email_domain}"
        newsletter_alias.note = (
            "SimpleLogin product release notes and security announcements"
        )
        newsletter_alias.created_at = ts(0, minutes=5)
        Session.commit()

        # Extra verified mailboxes
        work_mb = Mailbox.create(
            user_id=user.id,
            email=f"work-inbox@{email_domain}",
            verified=True,
            created_at=ts(0, minutes=15),
            commit=True,
        )
        billing_mb = Mailbox.create(
            user_id=user.id,
            email=f"billing-inbox@{email_domain}",
            verified=True,
            created_at=ts(0, minutes=30),
            commit=True,
        )
        mailbox_by_email = {
            default_mb.email: default_mb,
            work_mb.email: work_mb,
            billing_mb.email: billing_mb,
        }

        # Custom domains: one verified ready domain + one unverified pending domain
        acme_domain = CustomDomain.create(
            user_id=user.id,
            domain="acme-studio.lan",
            name="Acme Studio",
            verified=True,
            ownership_verified=True,
            dkim_verified=True,
            spf_verified=True,
            dmarc_verified=True,
            catch_all=True,
            random_prefix_generation=True,
            ownership_txt_token="sl-verification-acme-studio-lan-001",
            created_at=ts(0, hours=1),
            commit=True,
        )
        DomainMailbox.create(
            domain_id=acme_domain.id, mailbox_id=default_mb.id, commit=True
        )
        DomainMailbox.create(
            domain_id=acme_domain.id, mailbox_id=work_mb.id, commit=True
        )

        CustomDomain.create(
            user_id=user.id,
            domain="staging-mail.lan",
            verified=False,
            ownership_verified=False,
            dkim_verified=False,
            spf_verified=False,
            dmarc_verified=False,
            catch_all=False,
            random_prefix_generation=False,
            ownership_txt_token="sl-verification-staging-mail-lan-002",
            created_at=ts(1, hours=2),
            commit=True,
        )

        # Directories
        newsletters_dir = Directory.create(
            user_id=user.id,
            name="newsletters",
            disabled=False,
            created_at=ts(0, hours=1, minutes=30),
            commit=True,
        )
        DirectoryMailbox.create(
            directory_id=newsletters_dir.id, mailbox_id=default_mb.id, commit=True
        )
        DirectoryMailbox.create(
            directory_id=newsletters_dir.id, mailbox_id=work_mb.id, commit=True
        )

        shopping_dir = Directory.create(
            user_id=user.id,
            name="shopping",
            disabled=False,
            created_at=ts(0, hours=1, minutes=45),
            commit=True,
        )
        DirectoryMailbox.create(
            directory_id=shopping_dir.id, mailbox_id=default_mb.id, commit=True
        )

        # 9 more deterministic aliases (10 total including simplelogin-newsletter@sl.lan)
        alias_specs = [
            {
                "email": f"legacy-forum@{email_domain}",
                "mailbox": default_mb,
                "name": None,
                "note": "Archived community forum login disabled after spam surge",
                "enabled": False,
                "pinned": False,
                "created_at": ts(0, hours=4),
            },
            {
                "email": "billing@acme-studio.lan",
                "mailbox": billing_mb,
                "custom_domain_id": acme_domain.id,
                "name": "Acme Billing",
                "note": "Vendor invoices, cloud hosting bills, and accounting statements",
                "enabled": True,
                "pinned": True,
                "created_at": ts(1, hours=1),
            },
            {
                "email": "github@acme-studio.lan",
                "mailbox": work_mb,
                "extra_mailboxes": [default_mb],
                "custom_domain_id": acme_domain.id,
                "name": "Acme Engineering",
                "note": "GitHub organization alerts, pull request notifications, and CI digests",
                "enabled": True,
                "pinned": True,
                "created_at": ts(2, hours=2, minutes=15),
            },
            {
                "email": "design-ops@acme-studio.lan",
                "mailbox": work_mb,
                "custom_domain_id": acme_domain.id,
                "name": "Design Ops",
                "note": "Figma, asset library licenses, and typography vendor accounts",
                "enabled": True,
                "pinned": False,
                "created_at": ts(3, hours=3, minutes=30),
            },
            {
                "email": "support@acme-studio.lan",
                "mailbox": work_mb,
                "custom_domain_id": acme_domain.id,
                "name": "Customer Desk",
                "note": "Client support inquiries and vendor escalation contact",
                "enabled": True,
                "pinned": False,
                "created_at": ts(4, hours=6),
            },
            {
                "email": "aws-alerts@acme-studio.lan",
                "mailbox": work_mb,
                "custom_domain_id": acme_domain.id,
                "name": "Infra Alerts",
                "note": "Cloud infrastructure billing alarms and status alerts",
                "enabled": True,
                "pinned": False,
                "created_at": ts(5, hours=0, minutes=45),
            },
            {
                "email": f"payroll-portal@{email_domain}",
                "mailbox": billing_mb,
                "name": "Payroll Desk",
                "note": "Monthly payroll confirmations and tax filing notices",
                "enabled": True,
                "pinned": False,
                "created_at": ts(6, hours=1, minutes=20),
            },
            {
                "email": f"cloud-storage@{email_domain}",
                "mailbox": default_mb,
                "name": "Backup Storage",
                "note": "Offsite encrypted backup reports and storage quota notices",
                "enabled": True,
                "pinned": False,
                "created_at": ts(7, hours=5, minutes=10),
            },
            {
                "email": f"newsletters/weekly-digest@{email_domain}",
                "mailbox": default_mb,
                "directory_id": newsletters_dir.id,
                "name": None,
                "note": "Curated developer and security newsletters via newsletters directory",
                "enabled": True,
                "pinned": False,
                "created_at": ts(8, hours=7),
            },
        ]

        alias_by_email = {newsletter_alias.email: newsletter_alias}
        for spec in alias_specs:
            extra_mbs = spec.pop("extra_mailboxes", [])
            mb = spec.pop("mailbox")
            alias = Alias.create(
                user_id=user.id,
                mailbox_id=mb.id,
                commit=True,
                **spec,
            )
            for extra_mb in extra_mbs:
                AliasMailbox.create(
                    alias_id=alias.id, mailbox_id=extra_mb.id, commit=True
                )
            alias_by_email[alias.email] = alias

        # Contacts and EmailLogs (6 contacts, 10 email logs: 6 forwarded, 2 replied, 2 blocked)
        contact_specs = [
            {
                "alias": "billing@acme-studio.lan",
                "website_email": "invoices@stripe.example",
                "name": "Stripe Billing",
                "website_from": "Stripe Billing <invoices@stripe.example>",
                "reply_email": f"reply+billing-stripe@{email_domain}",
                "block_forward": False,
                "created_at": ts(1, hours=2),
                "logs": [
                    {"is_reply": False, "blocked": False, "created_at": ts(9, hours=1, minutes=15)},
                    {"is_reply": True, "blocked": False, "created_at": ts(9, hours=3, minutes=20)},
                ],
            },
            {
                "alias": "billing@acme-studio.lan",
                "website_email": "billing@hetzner.example",
                "name": "Hetzner Accounting",
                "website_from": "Hetzner Accounting <billing@hetzner.example>",
                "reply_email": f"reply+billing-hetzner@{email_domain}",
                "block_forward": False,
                "created_at": ts(2, hours=4),
                "logs": [
                    {"is_reply": False, "blocked": False, "created_at": ts(10, hours=6, minutes=5)},
                ],
            },
            {
                "alias": "github@acme-studio.lan",
                "website_email": "notifications@github.example",
                "name": "GitHub Notifications",
                "website_from": "GitHub Notifications <notifications@github.example>",
                "reply_email": f"reply+github-notif@{email_domain}",
                "block_forward": False,
                "created_at": ts(2, hours=3),
                "logs": [
                    {"is_reply": False, "blocked": False, "created_at": ts(11, hours=0, minutes=30)},
                    {"is_reply": False, "blocked": False, "created_at": ts(12, hours=1, minutes=45)},
                    {"is_reply": True, "blocked": False, "created_at": ts(12, hours=2, minutes=15)},
                ],
            },
            {
                "alias": "aws-alerts@acme-studio.lan",
                "website_email": "alerts@cloudops.example",
                "name": "CloudWatch Monitor",
                "website_from": "CloudWatch Monitor <alerts@cloudops.example>",
                "reply_email": f"reply+aws-alerts@{email_domain}",
                "block_forward": False,
                "created_at": ts(5, hours=1),
                "logs": [
                    {"is_reply": False, "blocked": False, "created_at": ts(13, hours=8)},
                ],
            },
            {
                "alias": f"newsletters/weekly-digest@{email_domain}",
                "website_email": "editor@pgweekly.example",
                "name": "Postgres Weekly",
                "website_from": "Postgres Weekly <editor@pgweekly.example>",
                "reply_email": f"reply+pg-weekly@{email_domain}",
                "block_forward": False,
                "created_at": ts(8, hours=8),
                "logs": [
                    {"is_reply": False, "blocked": False, "created_at": ts(14, hours=2)},
                ],
            },
            {
                "alias": f"newsletters/weekly-digest@{email_domain}",
                "website_email": "deals@promo-blast.example",
                "name": "Daily Deals",
                "website_from": "Daily Deals <deals@promo-blast.example>",
                "reply_email": f"reply+daily-deals@{email_domain}",
                "block_forward": True,
                "created_at": ts(8, hours=9),
                "logs": [
                    {"is_reply": False, "blocked": True, "created_at": ts(14, hours=3)},
                    {"is_reply": False, "blocked": True, "created_at": ts(14, hours=4)},
                ],
            },
        ]

        latest_log_by_alias = {}
        for cspec in contact_specs:
            alias = alias_by_email[cspec["alias"]]
            contact = Contact.create(
                user_id=user.id,
                alias_id=alias.id,
                website_email=cspec["website_email"],
                name=cspec["name"],
                website_from=cspec["website_from"],
                reply_email=cspec["reply_email"],
                block_forward=cspec["block_forward"],
                created_at=cspec["created_at"],
                commit=True,
            )
            for lspec in cspec["logs"]:
                log = EmailLog.create(
                    user_id=user.id,
                    contact_id=contact.id,
                    alias_id=alias.id,
                    mailbox_id=alias.mailbox_id,
                    is_reply=lspec["is_reply"],
                    blocked=lspec["blocked"],
                    bounced=False,
                    created_at=lspec["created_at"],
                    commit=True,
                )
                prev = latest_log_by_alias.get(alias.id)
                if prev is None or log.created_at >= prev.created_at:
                    latest_log_by_alias[alias.id] = log

        for alias_id, log in latest_log_by_alias.items():
            alias = Alias.get(alias_id)
            alias.last_email_log_id = log.id
        Session.commit()

        # Deterministic API keys (ApiKey.create overrides code, so assign after create)
        k1 = ApiKey.create(
            user_id=user.id,
            name="Acme CLI Automation",
            times=14,
            last_used=ts(14, hours=1, minutes=30),
            created_at=ts(0, hours=2),
        )
        k1.code = "sl_seed_apikey_acme_cli_automation_0000000000000000000000000001"
        k2 = ApiKey.create(
            user_id=user.id,
            name="Firefox Browser Extension",
            times=0,
            last_used=None,
            created_at=ts(9, hours=6),
        )
        k2.code = "sl_seed_apikey_firefox_extension_000000000000000000000000002"
        Session.commit()

        fingerprint = compute_fingerprint(user)
        print(
            f"Seed ready (profile={SEED_PROFILE}, domain={sl_domain.domain if sl_domain else email_domain}, "
            f"user={user.email}, mailboxes={len(mailbox_by_email)}, aliases={len(alias_by_email)}, "
            f"contacts={len(contact_specs)}, logs=10, api_keys=2)"
        )
        print(f"SEED FINGERPRINT: {fingerprint}")


if __name__ == "__main__":
    main()
