from piccolo.table import Table
from piccolo.columns import Varchar, Date, Timestamp, ForeignKey
from piccolo.columns.defaults.timestamp import TimestampNow
from tables.dock import Dock


class LifeJacket(Table):
    jacket_code = Varchar(length=50, unique=True)
    size = Varchar(length=20)
    dock = ForeignKey(references=Dock, null=True)
    status = Varchar(length=20, default="在库")
    last_clean_date = Date(null=True)
    responsible_person = Varchar(length=100, null=True)
    created_at = Timestamp(default=TimestampNow())
