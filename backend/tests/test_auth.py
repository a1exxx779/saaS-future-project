import pytest

from app.core.security import create_access_token, decode_access_token, get_password_hash, verify_password
from app.db.database import SessionLocal, init_db
from app.db.models import UserDB


@pytest.fixture(autouse=True)
def setup_db():
    init_db()


def test_password_hashing():
    raw_pwd = "SuperSecretPassword123!"
    hashed = get_password_hash(raw_pwd)

    assert hashed != raw_pwd
    assert verify_password(raw_pwd, hashed) is True
    assert verify_password("WrongPassword!", hashed) is False


def test_jwt_token_encode_decode():
    token_data = {"sub": "usr-test1234", "email": "devops@company.com"}
    token = create_access_token(data=token_data)

    assert isinstance(token, str)
    decoded = decode_access_token(token)
    assert decoded is not None
    assert decoded["sub"] == "usr-test1234"
    assert decoded["email"] == "devops@company.com"


def test_user_db_persistence():
    db = SessionLocal()
    import uuid
    test_id = f"usr-{uuid.uuid4().hex[:8]}"
    test_email = f"admin-{uuid.uuid4().hex[:6]}@saas.io"
    try:
        user = UserDB(org_id="org-default", id=test_id, email=test_email, hashed_password=get_password_hash("Secret123!"), full_name="DevOps Lead")
        db.add(user)
        db.commit()

        retrieved = db.query(UserDB).filter(UserDB.id == test_id).first()
        assert retrieved is not None
        assert retrieved.email == test_email
        assert retrieved.full_name == "DevOps Lead"

        # Cleanup
        db.delete(retrieved)
        db.commit()
    finally:
        db.close()
