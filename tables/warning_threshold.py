from piccolo.table import Table
from piccolo.columns import Varchar, Integer, Timestamp, Text
from piccolo.columns.defaults.timestamp import TimestampNow


class WarningThreshold(Table):
    key = Varchar(length=100, unique=True)
    value = Integer()
    name = Varchar(length=200)
    description = Text(null=True)
    unit = Varchar(length=20, default="天")
    updated_at = Timestamp(default=TimestampNow())
