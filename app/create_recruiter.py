"""Provision a recruiter from a trusted console, including on HTTPS deployments."""
import secrets
from getpass import getpass

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.api.auth import Credentials, Recruiter, hash_password
from app.db.session import SessionLocal, init_db


def main():
    username = input("Recruiter username: ").strip()
    password = getpass("Password (at least 12 characters): ")
    if password != getpass("Confirm password: "):
        raise SystemExit("Passwords did not match.")
    try:
        credentials = Credentials(username=username, password=password)
    except ValidationError:
        raise SystemExit("Use 3–80 username characters (letters, digits, _ . @ -) and a 12–200 character password.")
    init_db()
    with SessionLocal() as db:
        db.add(Recruiter(username=credentials.username.lower(),
                         password_hash=hash_password(password, secrets.token_hex(16))))
        try:
            db.commit()
        except IntegrityError:
            raise SystemExit("The recruiter account already exists.")
    print("Recruiter created.")


if __name__ == "__main__":
    main()
