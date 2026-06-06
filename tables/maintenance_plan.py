from piccolo.table import Table
from piccolo.columns import Varchar, Date, Timestamp, ForeignKey, Text, Integer
from piccolo.columns.defaults.timestamp import TimestampNow
from tables.life_jacket import LifeJacket


class MaintenancePlan(Table):
    plan_no = Varchar(length=50, unique=True)
    life_jacket = ForeignKey(references=LifeJacket)
    plan_type = Varchar(length=30)
    plan_date = Date()
    description = Text(null=True)
    frequency_basis = Varchar(length=50, null=True)
    usage_count = Integer(default=0)
    last_clean_date = Date(null=True)
    last_check_date = Date(null=True)
    responsible_person = Varchar(length=100, null=True)
    status = Varchar(length=20, default="待执行")
    actual_date = Date(null=True)
    result = Text(null=True)
    operator = Varchar(length=100, null=True)
    remark = Text(null=True)
    created_at = Timestamp(default=TimestampNow())
    updated_at = Timestamp(default=TimestampNow())
