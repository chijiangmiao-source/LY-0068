from piccolo.table import Table
from piccolo.columns import Varchar, Text, Timestamp, ForeignKey
from piccolo.columns.defaults.timestamp import TimestampNow
from tables.dock import Dock


class DryingArea(Table):
    name = Varchar(length=100, unique=True)
    location = Varchar(length=255, null=True)
    description = Text(null=True)
    dock = ForeignKey(references=Dock, null=True)
    created_at = Timestamp(default=TimestampNow())
