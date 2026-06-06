from piccolo.table import Table
from piccolo.columns import Varchar, Boolean, Timestamp
from piccolo.columns.defaults.timestamp import TimestampNow
import bcrypt


class User(Table):
    username = Varchar(length=50, unique=True)
    password_hash = Varchar(length=255)
    full_name = Varchar(length=100)
    is_active = Boolean(default=True)
    created_at = Timestamp(default=TimestampNow())

    def set_password(self, password: str):
        self.password_hash = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

    def check_password(self, password: str) -> bool:
        return bcrypt.checkpw(password.encode('utf-8'), self.password_hash.encode('utf-8'))
