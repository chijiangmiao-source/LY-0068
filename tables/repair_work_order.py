from piccolo.table import Table
from piccolo.columns import Varchar, Date, Timestamp, ForeignKey, Text, Integer
from piccolo.columns.defaults.timestamp import TimestampNow
from tables.life_jacket import LifeJacket
from tables.user import User
from tables.damage_report import DamageReport
from tables.stock_check_discrepancy import StockCheckDiscrepancy


class RepairWorkOrder(Table):
    work_order_no = Varchar(length=50, unique=True)
    life_jacket = ForeignKey(references=LifeJacket)
    problem_type = Varchar(length=50)
    description = Text()
    source = Varchar(length=30, default="手动创建")
    damage_report = ForeignKey(references=DamageReport, null=True)
    stock_discrepancy = ForeignKey(references=StockCheckDiscrepancy, null=True)
    responsible_person = Varchar(length=100, null=True)
    priority = Varchar(length=20, default="普通")
    status = Varchar(length=20, default="待维修")
    repair_result = Text(null=True)
    completed_date = Date(null=True)
    created_by = Varchar(length=100, null=True)
    remark = Text(null=True)
    created_at = Timestamp(default=TimestampNow())
    updated_at = Timestamp(default=TimestampNow())
