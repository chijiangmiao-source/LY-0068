from piccolo.table import Table
from piccolo.columns import Varchar, Date, Timestamp, ForeignKey, Text
from piccolo.columns.defaults.timestamp import TimestampNow
from tables.life_jacket import LifeJacket
from tables.dock import Dock
from tables.distribution_record import DistributionRecord


class RecoveryRecord(Table):
    life_jacket = ForeignKey(references=LifeJacket)
    distribution_record = ForeignKey(references=DistributionRecord)
    recovery_date = Date()
    recovery_dock = ForeignKey(references=Dock)
    recycler = Varchar(length=100)
    condition = Varchar(length=50, default="完好")
    remark = Text(null=True)
    created_at = Timestamp(default=TimestampNow())
