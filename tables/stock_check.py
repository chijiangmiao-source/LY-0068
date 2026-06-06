from piccolo.table import Table
from piccolo.columns import Varchar, Date, Timestamp, ForeignKey, Integer, Text
from piccolo.columns.defaults.timestamp import TimestampNow
from tables.dock import Dock
from tables.drying_area import DryingArea
from tables.drying_rack import DryingRack


class StockCheck(Table):
    check_type = Varchar(length=20)
    dock = ForeignKey(references=Dock, null=True)
    drying_area = ForeignKey(references=DryingArea, null=True)
    drying_rack = ForeignKey(references=DryingRack, null=True)
    check_date = Date()
    operator = Varchar(length=100, null=True)
    status = Varchar(length=20, default="待盘点")
    expected_count = Integer(default=0)
    actual_stock_count = Integer(null=True)
    actual_rack_count = Integer(null=True)
    remark = Text(null=True)
    created_at = Timestamp(default=TimestampNow())
