from piccolo.table import Table
from piccolo.columns import Varchar, Timestamp, ForeignKey, Text, Boolean
from piccolo.columns.defaults.timestamp import TimestampNow
from tables.stock_check import StockCheck
from tables.life_jacket import LifeJacket


class StockCheckItem(Table):
    stock_check = ForeignKey(references=StockCheck)
    life_jacket = ForeignKey(references=LifeJacket)
    expected_status = Varchar(length=20, null=True)
    expected_location = Varchar(length=100, null=True)
    actual_found = Varchar(length=10, null=True)
    actual_status = Varchar(length=20, null=True)
    actual_location = Varchar(length=100, null=True)
    physical_condition = Varchar(length=50, null=True)
    remark = Text(null=True)
    is_extra = Boolean(default=False)
    extra_jacket_code = Varchar(length=50, null=True)
    created_at = Timestamp(default=TimestampNow())
