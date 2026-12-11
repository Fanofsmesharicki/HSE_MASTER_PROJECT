import os
from datetime import datetime, timedelta, timezone
from secrets import compare_digest
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer

from .schemas import Token


ISSUER = 'text-utility-service'
oauth2 = OAuth2PasswordBearer(tokenUrl='token')


class Auth:
    def __init__(self):
        self.user = os.environ.get('SERVICE_USERNAME', '')
        self.password = os.environ.get('SERVICE_PASSWORD', '')
        self.secret = os.environ.get('JWT_SECRET', '')
        if not self.user or not self.password or len(self.secret) < 32:
            raise RuntimeError('Set SERVICE_USERNAME, SERVICE_PASSWORD and JWT_SECRET (at least 32 characters)')

    def login(self, username: str, password: str) -> Token:
        valid_user = compare_digest(username.encode(), self.user.encode())
        valid_password = compare_digest(password.encode(), self.password.encode())
        if not (valid_user and valid_password):
            raise unauthorized()
        now = datetime.now(timezone.utc)
        token = jwt.encode({'sub': self.user, 'iss': ISSUER, 'iat': now, 'exp': now + timedelta(hours=1)},
                           self.secret, algorithm='HS256')
        return Token(access_token=token)

    def check(self, token: str) -> str:
        try:
            payload = jwt.decode(token, self.secret, algorithms=['HS256'], issuer=ISSUER,
                                 options={'require': ['sub', 'iss', 'exp']})
            if payload['sub'] == self.user:
                return payload['sub']
        except jwt.InvalidTokenError:
            pass
        raise unauthorized()


def unauthorized():
    return HTTPException(401, 'Invalid credentials or token', headers={'WWW-Authenticate': 'Bearer'})


def current_user(request: Request, token: Annotated[str, Depends(oauth2)]) -> str:
    return request.app.state.auth.check(token)
