"""python -m app.cli create-admin EMAIL NAME   (password from the prompt, or from stdin when piped)"""

import argparse
import getpass
import sys

from pydantic import ValidationError
from sqlalchemy import select

from app.api.auth import audit, hasher
from app.api.users import UserIn
from app.db import session_factory
from app.models import Role, User


def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-admin")
    create.add_argument("email")
    create.add_argument("name")
    args = parser.parse_args()

    password = getpass.getpass("Mật khẩu (từ 12 ký tự): ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
    try:
        body = UserIn(email=args.email, name=args.name, role=Role.admin, password=password)
    except ValidationError as exc:
        sys.exit("; ".join(f"{e['loc'][0]}: {e['msg']}" for e in exc.errors()))
    with session_factory()() as db:
        if db.scalar(select(User).where(User.email == body.email)):
            sys.exit("Email này đã có tài khoản.")
        user = User(email=body.email, name=body.name, role=body.role, password_hash=hasher.hash(body.password))
        db.add(user)
        db.flush()
        audit(db, user, "user.bootstrap_admin")
        db.commit()
    print(f"Đã tạo quản trị viên {body.email}")


if __name__ == "__main__":
    main()
