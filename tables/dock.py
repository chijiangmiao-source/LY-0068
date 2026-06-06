from piccolo.table import Table
from piccolo.columns import Varchar, Text, Timestamp
from piccolo.columns.defaults.timestamp import TimestampNow


class Dock(Table):
    name = Varchar(length=100, unique=True)
    location = Varchar(length=255, null=True)
    description = Text(null=True)
    manager = Varchar(length=100, null=True)
    phone = Varchar(length=20, null=True)
    created_at = Timestamp(default=TimestampNow())
