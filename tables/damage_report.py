from piccolo.table import Table
from piccolo.columns import Varchar, Date, Timestamp, ForeignKey, Text
from piccolo.columns.defaults.timestamp import TimestampNow
from tables.life_jacket import LifeJacket


class DamageReport(Table):
    life_jacket = ForeignKey(references=LifeJacket)
    report_date = Date()
    reporter = Varchar(length=100)
    damage_level = Varchar(length=20, default="一般")
    description = Text()
    status = Varchar(length=20, default="待处理")
    handler = Varchar(length=100, null=True)
    handle_remark = Text(null=True)
    created_at = Timestamp(default=TimestampNow())
