import jwt

from core.config import settings
from core.security import create_access_token, decode_access_token


def test_token_round_trip():
    assert decode_access_token(create_access_token("user-1")) == "user-1"


def test_rejects_bad_tokens():
    good = {"sub": "user-1", "exp": 4102444800}
    assert decode_access_token("not a token") is None
    assert decode_access_token(jwt.encode(good, "some-other-secret-of-a-decent-length", algorithm="HS256")) is None
    assert decode_access_token(jwt.encode(good, None, algorithm="none")) is None
    assert decode_access_token(jwt.encode({**good, "exp": 1}, settings.jwt_secret, algorithm=settings.jwt_algorithm)) is None
