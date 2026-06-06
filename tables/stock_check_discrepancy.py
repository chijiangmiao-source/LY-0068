from piccolo.table import Table
from piccolo.columns import Varchar, Date, Timestamp, ForeignKey, Text
from piccolo.columns.defaults.timestamp import TimestampNow
from tables.stock_check import StockCheck
from tables.life_jacket import LifeJacket


class StockCheckDiscrepancy(Table):
    stock_check = ForeignKey(references=StockCheck)
    life_jacket = ForeignKey(references=LifeJacket, null=True)
    discrepancy_type = Varchar(length=30)
    description = Text(null=True)
    expected_value = Varchar(length=255, null=True)
    actual_value = Varchar(length=255, null=True)
    status = Varchar(length=20, default="待处理")
    handler = Varchar(length=100, null=True)
    handle_remark = Text(null=True)
    handle_date = Date(null=True)
    created_at = Timestamp(default=TimestampNow())
