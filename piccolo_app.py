from piccolo.apps.migrations.auto.migration_manager import MigrationManager
from piccolo.apps.user.tables import BaseUser

from tables import User, Dock, DryingArea, DryingRack, LifeJacket
from tables import DistributionRecord, RecoveryRecord, DryingRecord, DamageReport

APP_REGISTRY = {
    "default": "piccolo_conf",
    "piccolo_admin": "piccolo_admin.piccolo_conf",
}

MIGRATION_MANAGER = MigrationManager()

TABLE_CLASSES = [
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
