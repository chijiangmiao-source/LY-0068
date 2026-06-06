import asyncio
from datetime import date
from piccolo_conf import DB
from tables import User, Dock, DryingArea, DryingRack, LifeJacket
from tables import DistributionRecord, RecoveryRecord, DryingRecord, DamageReport
from tables import WarningThreshold, StockCheck, StockCheckItem, StockCheckDiscrepancy


DEFAULT_THRESHOLDS = [
    {
        "key": "overdue_not_recovered_days",
        "value": 3,
        "name": "超期未回收预警阈值",
        "description": "救生衣发放后超过该天数未回收即触发预警",
        "unit": "天",
    },
    {
        "key": "drying_timeout_days",
        "value": 2,
        "name": "晾挂超时预警阈值",
        "description": "救生衣晾挂超过该天数未下架即触发预警",
        "unit": "天",
    },
    {
        "key": "long_not_cleaned_days",
        "value": 30,
        "name": "长期未清洗预警阈值",
        "description": "救生衣超过该天数未清洗即触发预警",
        "unit": "天",
    },
    {
        "key": "damage_pending_days",
        "value": 1,
        "name": "损坏未处理预警阈值",
        "description": "损坏上报后超过该天数未处理即触发预警",
        "unit": "天",
    },
]


async def init_db():
    tables = [
        User,
        Dock,
        DryingArea,
        DryingRack,
        LifeJacket,
        DistributionRecord,
        RecoveryRecord,
        DryingRecord,
        DamageReport,
        WarningThreshold,
        StockCheck,
        StockCheckItem,
        StockCheckDiscrepancy,
    ]

    for table in tables:
        if not table.table_exists().run_sync():
            table.create_table(if_not_exists=True).run_sync()
            print(f"Created table: {table._meta.tablename}")
        else:
            print(f"Table already exists: {table._meta.tablename}")

    existing_admin = User.select().where(User.username == "admin").run_sync()
    if not existing_admin:
        admin = User(
            username="admin",
            full_name="系统管理员",
            is_active=True,
        )
        admin.set_password("admin123")
        admin.save().run_sync()
        print("Created default admin user: admin / admin123")
    else:
        print("Admin user already exists")

    for th in DEFAULT_THRESHOLDS:
        existing = WarningThreshold.select().where(WarningThreshold.key == th["key"]).first().run_sync()
        if not existing:
            WarningThreshold(**th).save().run_sync()
            print(f"Created default threshold: {th['name']} = {th['value']}{th['unit']}")
        else:
            print(f"Threshold already exists: {th['name']}")

    print("\nDatabase initialization complete!")


if __name__ == "__main__":
    asyncio.run(init_db())
