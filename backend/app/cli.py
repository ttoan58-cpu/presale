"""Account commands for whoever runs the server.

python -m app.cli create-admin EMAIL NAME
python -m app.cli set-password EMAIL
python -m app.cli has-admin                 (exit code 0 when an active admin exists)

The password comes from the prompt, or from stdin when piped.
"""

import argparse
import getpass
import sys

from pydantic import ValidationError
from sqlalchemy import delete, select

from app.api.auth import audit, hasher
from app.api.users import UserIn
from app.db import session_factory
from app.models import AuthSession, Role, User


def read_password() -> str:
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\n")
    while True:
        password = getpass.getpass("Mật khẩu (từ 12 ký tự): ")
        if len(password) < 12:
            print("Mật khẩu cần ít nhất 12 ký tự.")
        elif getpass.getpass("Nhập lại mật khẩu: ") != password:
            print("Hai lần nhập không giống nhau.")
        else:
            return password


def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-admin")
    create.add_argument("email")
    create.add_argument("name")
    reset = commands.add_parser("set-password")
    reset.add_argument("email")
    commands.add_parser("has-admin")
    args = parser.parse_args()

    with session_factory()() as db:
        if args.command == "has-admin":
            sys.exit(0 if db.scalar(select(User.id).where(User.role == Role.admin, User.active).limit(1)) else 1)

        user = db.scalar(select(User).where(User.email == args.email.strip().lower()))
        if args.command == "create-admin" and user:
            sys.exit("Email này đã có tài khoản.")
        if args.command == "set-password" and not user:
            sys.exit("Không có tài khoản với email này.")
        try:
            body = UserIn(email=args.email, name=user.name if user else args.name, role=Role.admin, password=read_password())
        except ValidationError as exc:
            sys.exit("; ".join(f"{e['loc'][0]}: {e['msg']}" for e in exc.errors()))

        if user:
            user.password_hash = hasher.hash(body.password)
            user.failed_logins, user.locked_until = 0, None
            db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
            audit(db, user, "user.password_reset_by_cli")
        else:
            user = User(email=body.email, name=body.name, role=body.role, password_hash=hasher.hash(body.password))
            db.add(user)
            db.flush()
            audit(db, user, "user.bootstrap_admin")
        db.commit()
    print(f"Đã lưu tài khoản {body.email}")


if __name__ == "__main__":
    main()
