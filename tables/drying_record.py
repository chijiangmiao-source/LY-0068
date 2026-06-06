from piccolo.table import Table
from piccolo.columns import Varchar, Date, Timestamp, ForeignKey, Text
from piccolo.columns.defaults.timestamp import TimestampNow
from tables.life_jacket import LifeJacket
from tables.drying_rack import DryingRack


class DryingRecord(Table):
    life_jacket = ForeignKey(references=LifeJacket)
    drying_rack = ForeignKey(references=DryingRack)
    hang_date = Date()
    take_down_date = Date(null=True)
    operator = Varchar(length=100)
    status = Varchar(length=20, default="晾挂中")
    remark = Text(null=True)
    created_at = Timestamp(default=TimestampNow())
