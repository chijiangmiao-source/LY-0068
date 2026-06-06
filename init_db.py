import asyncio
from datetime import date
from piccolo_conf import DB
from tables import User, Dock, DryingArea, DryingRack, LifeJacket
from tables import DistributionRecord, RecoveryRecord, DryingRecord, DamageReport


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

    print("\nDatabase initialization complete!")


if __name__ == "__main__":
    asyncio.run(init_db())
