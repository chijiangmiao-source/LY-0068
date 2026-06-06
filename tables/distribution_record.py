from piccolo.table import Table
from piccolo.columns import Varchar, Date, Timestamp, ForeignKey, Text
from piccolo.columns.defaults.timestamp import TimestampNow
from tables.life_jacket import LifeJacket
from tables.dock import Dock


class DistributionRecord(Table):
    life_jacket = ForeignKey(references=LifeJacket)
    recipient_name = Varchar(length=100)
    recipient_phone = Varchar(length=20, null=True)
    distribute_date = Date()
    distribute_dock = ForeignKey(references=Dock)
    operator = Varchar(length=100)
    remark = Text(null=True)
    is_recycled = Varchar(length=10, default="否")
    created_at = Timestamp(default=TimestampNow())
