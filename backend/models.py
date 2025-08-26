from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy import func
import uuid

db = SQLAlchemy()

def gen_uuid():
    return str(uuid.uuid4())

class Item(db.Model):
    __tablename__ = "items"
    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sku = db.Column(db.String, unique=True, nullable=False)
    name = db.Column(db.String, nullable=False)
    reorder_min = db.Column(db.Integer, nullable=False, default=50)
    reorder_max = db.Column(db.Integer, nullable=False, default=70)
    created_at = db.Column(db.DateTime(timezone=True), server_default=func.now())

class InventoryLevel(db.Model):
    __tablename__ = "inventory_levels"
    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id = db.Column(UUID(as_uuid=True), db.ForeignKey("items.id", ondelete="CASCADE"), nullable=False)
    on_hand = db.Column(db.Integer, nullable=False)
    as_of_date = db.Column(db.DateTime(timezone=True), server_default=func.now())

class SalesDaily(db.Model):
    __tablename__ = "sales_daily"
    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id = db.Column(UUID(as_uuid=True), db.ForeignKey("items.id", ondelete="CASCADE"), nullable=False)
    sales_date = db.Column(db.Date, nullable=False)
    units_sold = db.Column(db.Integer, nullable=False)

class InboundOrder(db.Model):
    __tablename__ = "inbound_orders"
    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id = db.Column(UUID(as_uuid=True), db.ForeignKey("items.id", ondelete="CASCADE"), nullable=False)
    qty = db.Column(db.Integer, nullable=False)
    eta = db.Column(db.Date)
    status = db.Column(db.String, nullable=False, default="open")  # open|cancelled|received
    created_at = db.Column(db.DateTime(timezone=True), server_default=func.now())

class BulkOrder(db.Model):
    __tablename__ = "bulk_orders"
    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id = db.Column(UUID(as_uuid=True), db.ForeignKey("items.id", ondelete="CASCADE"), nullable=False)
    qty = db.Column(db.Integer, nullable=False)
    due_date = db.Column(db.Date, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), server_default=func.now())

class Recommendation(db.Model):
    __tablename__ = "recommendations"
    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id = db.Column(UUID(as_uuid=True), db.ForeignKey("items.id", ondelete="CASCADE"), nullable=False)
    run_ts = db.Column(db.DateTime(timezone=True), server_default=func.now())
    action = db.Column(db.String, nullable=False)  # buy|hold|stop_inbound|bulk_inbound
    details = db.Column(JSONB, nullable=False)
    engine_note = db.Column(db.Text)

class RuleLog(db.Model):
    __tablename__ = "rules_log"
    id = db.Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    item_id = db.Column(UUID(as_uuid=True), db.ForeignKey("items.id", ondelete="CASCADE"), nullable=False)
    run_ts = db.Column(db.DateTime(timezone=True), server_default=func.now())
    rule_name = db.Column(db.String, nullable=False)
    fired = db.Column(db.Boolean, nullable=False)
    note = db.Column(db.Text)
