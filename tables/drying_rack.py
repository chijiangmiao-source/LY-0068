from piccolo.table import Table
from piccolo.columns import Varchar, Integer, Timestamp, ForeignKey
from piccolo.columns.defaults.timestamp import TimestampNow
from tables.drying_area import DryingArea


class DryingRack(Table):
    rack_code = Varchar(length=50, unique=True)
    drying_area = ForeignKey(references=DryingArea)
    capacity = Integer(default=10)
    current_count = Integer(default=0)
    status = Varchar(length=20, default="正常")
    created_at = Timestamp(default=TimestampNow())
