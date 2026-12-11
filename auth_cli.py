"""Admin CLI for local text-tagger accounts, roles, and invitations."""

from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path

from auth import (
    ROLE_ADMIN,
    ROLE_NONE,
    ROLE_VERIFIER,
    AuthStore,
)

def _load_dotenv():
    path = Path(__file__).with_name(".env")
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip().strip("'\"")
        if name and name not in os.environ:
            os.environ[name] = value


_load_dotenv()

DEFAULT_DB = Path(os.environ.get("AUTH_DB", "/app/auth.sqlite3"))


def _prompt_secret(label: str, confirm: bool = False) -> str:
    value = getpass.getpass(label)
    if confirm:
        again = getpass.getpass("Confirm " + label.lower())
        if value != again:
            raise SystemExit("values do not match")
    return value


def _store(args) -> AuthStore:
    return AuthStore(args.db)


def cmd_create_user(args) -> None:
    store = _store(args)
    password = _prompt_secret("Login password: ", confirm=True)
    passphrase = _prompt_secret("Recovery passphrase: ", confirm=True)
    user = store.create_user(args.username, password, passphrase, args.role)
    print(f"created {user['username']} role={user['role']} id={user['user_id']}")


def cmd_set_login_password(args) -> None:
    store = _store(args)
    password = _prompt_secret("New login password: ", confirm=True)
    user = store.set_login_password(args.username, password)
    print(f"updated login password for {user['username']}")


def cmd_set_recovery_passphrase(args) -> None:
    store = _store(args)
    passphrase = _prompt_secret("New recovery passphrase: ", confirm=True)
    user = store.set_recovery_passphrase(args.username, passphrase)
    print(f"updated recovery passphrase for {user['username']}")


def cmd_grant_role(args) -> None:
    store = _store(args)
    user = store.set_role(args.username, args.role)
    print(f"set {user['username']} role={user['role']}")


def cmd_revoke_role(args) -> None:
    store = _store(args)
    user = store.set_role(args.username, ROLE_NONE)
    print(f"set {user['username']} role={user['role']}")


def cmd_disable_user(args) -> None:
    store = _store(args)
    user = store.set_active(args.username, False)
    print(f"disabled {user['username']}")


def cmd_enable_user(args) -> None:
    store = _store(args)
    user = store.set_active(args.username, True)
    print(f"enabled {user['username']}")


def cmd_list_users(args) -> None:
    store = _store(args)
    for user in store.list_users():
        state = "active" if user["is_active"] else "disabled"
        print(f"{user['username']}\t{user['role']}\t{state}\t{user['user_id']}")


def cmd_create_invite(args) -> None:
    store = _store(args)
    invitation = store.create_invite(args.role, args.uses, args.expires_days * 24 * 60 * 60)
    print("invitation code (shown once):")
    print(invitation["code"])
    print(f"role={invitation['role']} uses={invitation['uses']}")


def cmd_list_invites(args) -> None:
    store = _store(args)
    for invite in store.list_invites():
        state = "revoked" if invite["revoked_at"] else "active"
        print(
            f"role={invite['role']}\tused={invite['used_count']}/{invite['max_uses']}"
            f"\t{state}\texpires_at={invite['expires_at']}"
        )


def cmd_revoke_invite(args) -> None:
    store = _store(args)
    if not store.revoke_invite(args.code):
        raise SystemExit("invitation code not found or already revoked")
    print("revoked invitation code")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(DEFAULT_DB), help="auth SQLite path")
    sub = parser.add_subparsers(required=True)

    create = sub.add_parser("create-user")
    create.add_argument("username")
    create.add_argument("--role", default=ROLE_NONE, choices=(ROLE_NONE, ROLE_VERIFIER, ROLE_ADMIN))
    create.set_defaults(func=cmd_create_user)

    set_password = sub.add_parser("set-login-password")
    set_password.add_argument("username")
    set_password.set_defaults(func=cmd_set_login_password)

    set_recovery = sub.add_parser("set-recovery-passphrase")
    set_recovery.add_argument("username")
    set_recovery.set_defaults(func=cmd_set_recovery_passphrase)

    grant = sub.add_parser("grant-role")
    grant.add_argument("username")
    grant.add_argument("role", choices=(ROLE_NONE, ROLE_VERIFIER, ROLE_ADMIN))
    grant.set_defaults(func=cmd_grant_role)

    revoke = sub.add_parser("revoke-role")
    revoke.add_argument("username")
    revoke.set_defaults(func=cmd_revoke_role)

    disable = sub.add_parser("disable-user")
    disable.add_argument("username")
    disable.set_defaults(func=cmd_disable_user)

    enable = sub.add_parser("enable-user")
    enable.add_argument("username")
    enable.set_defaults(func=cmd_enable_user)

    list_users = sub.add_parser("list-users")
    list_users.set_defaults(func=cmd_list_users)

    create_invite = sub.add_parser("create-invite")
    create_invite.add_argument("--role", default=ROLE_VERIFIER, choices=(ROLE_VERIFIER, ROLE_ADMIN))
    create_invite.add_argument("--uses", type=int, default=1)
    create_invite.add_argument("--expires-days", type=int, default=7)
    create_invite.set_defaults(func=cmd_create_invite)

    list_invites = sub.add_parser("list-invites")
    list_invites.set_defaults(func=cmd_list_invites)

    revoke_invite = sub.add_parser("revoke-invite")
    revoke_invite.add_argument("code")
    revoke_invite.set_defaults(func=cmd_revoke_invite)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
