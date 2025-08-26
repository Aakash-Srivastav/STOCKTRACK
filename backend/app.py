import os
from datetime import date, timedelta
from flask import Flask, render_template, request, redirect, url_for, flash
from dotenv import load_dotenv
from config import Config
from models import db, Item, InventoryLevel, SalesDaily, InboundOrder, BulkOrder, Recommendation, RuleLog
from rules_engine import SmartStockEngine, State
from sqlalchemy import func

load_dotenv()

app = Flask(__name__, template_folder="../frontend/templates", static_folder="../frontend/static")
app.config.from_object(Config)
db.init_app(app)

@app.cli.command("init-db")
def init_db():
    with app.app_context():
        db.create_all()
        print("Database tables ensured.")

def get_current_on_hand(item_id):
    rec = (db.session.query(InventoryLevel)
           .filter(InventoryLevel.item_id == item_id)
           .order_by(InventoryLevel.as_of_date.desc())
           .first())
    return rec.on_hand if rec else 0

def get_avg_daily_sales(item_id, days=7):
    rows = (db.session.query(func.avg(SalesDaily.units_sold))
            .filter(SalesDaily.item_id == item_id,
                    SalesDaily.sales_date >= date.today() - timedelta(days=days),
                    SalesDaily.sales_date <= date.today() + timedelta(days=days))
            .scalar())
    if rows is None:
        return None
    return int(rows)

def get_bulk_next_day_qty(item_id):
    bo = (db.session.query(BulkOrder)
          .filter(BulkOrder.item_id == item_id,
                  BulkOrder.due_date == date.today() + timedelta(days=1))
          .order_by(BulkOrder.created_at.desc())
          .first())
    return bo.qty if bo else 0

def log_rule(item_id, rule_name, fired, note):
    db.session.add(RuleLog(item_id=item_id, rule_name=rule_name, fired=fired, note=note))

def run_engine_for_item(item: Item):
    on_hand = get_current_on_hand(item.id)
    avg_sales = get_avg_daily_sales(item.id, 7)
    bulk_qty = get_bulk_next_day_qty(item.id)

    engine = SmartStockEngine(log_fn=lambda rn, f, n: log_rule(item.id, rn, f, n))
    engine.reset()
    engine.declare(State(
        sku=item.sku,
        item_id=str(item.id),
        on_hand=on_hand,
        avg_daily_sales=avg_sales,
        base_min=item.reorder_min,
        base_max=item.reorder_max,
        bulk_next_day=bulk_qty or 0
    ))
    engine.run()

    action, details = engine.recommendation

    engine_note = None
    if action == "bulk_inbound":
        qty = details["bulk_qty"]
        db.session.add(InboundOrder(item_id=item.id, qty=qty, eta=date.today() + timedelta(days=1), status="open"))
        engine_note = f"Created inbound for bulk {qty} due tomorrow."
    elif action == "buy":
        qty = details["buy_qty"]
        if qty > 0:
            db.session.add(InboundOrder(item_id=item.id, qty=qty, eta=None, status="open"))
            engine_note = f"Created inbound purchase of {qty} to reach target."
    elif action == "stop_inbound":
        open_orders = (db.session.query(InboundOrder)
                       .filter(InboundOrder.item_id == item.id, InboundOrder.status == "open")
                       .all())
        for o in open_orders:
            o.status = "cancelled"
        engine_note = f"Cancelled {len(open_orders)} open inbound order(s)."

    db.session.add(Recommendation(item_id=item.id, action=action, details=details, engine_note=engine_note))
    return action, details, on_hand, avg_sales, bulk_qty

@app.route("/")
def index():
    # items = Item.query.order_by(Item.sku).all()
    items = Item.query.order_by(Item.created_at).all()
    rows = []
    for it in items:
        on_hand = get_current_on_hand(it.id)
        avg_sales = get_avg_daily_sales(it.id, 7)
        bulk_qty = get_bulk_next_day_qty(it.id)
        last_rec = (db.session.query(Recommendation)
                    .filter(Recommendation.item_id == it.id)
                    .order_by(Recommendation.run_ts.desc())
                    .first())
        # rows.append(dict(item=it, on_hand=on_hand, avg_sales=avg_sales, bulk_qty=bulk_qty, last_rec=last_rec))
        rows.insert(0, dict(item=it, on_hand=on_hand, avg_sales=avg_sales, bulk_qty=bulk_qty, last_rec=last_rec))
    return render_template("index.html", rows=rows)

# @app.route("/")
# def index():
#     items = Item.query.order_by(Item.created_at.desc()).all()
#     today = date.today()

#     inventory_data = {}
#     for item in items:
#         on_hand = get_current_on_hand(item.id)
#         avg_sales = get_avg_daily_sales(item.id, 7)
#         bulk_qty = get_bulk_next_day_qty(item.id)
#         latest = (InventoryLevel.query
#                   .filter(InventoryLevel.item_id == item.id,
#                           func.date(InventoryLevel.updated_at) == today)
#                   .order_by(InventoryLevel.updated_at.desc())
#                   .first())
#         inventory_data[item.id] = latest.quantity if latest else 0

#     return render_template("index.html", items=items, inventory=inventory_data)


@app.route("/item/<uuid:item_id>")
def item_detail(item_id):
    item = Item.query.get_or_404(item_id)
    inventory = (db.session.query(InventoryLevel)
                 .filter(InventoryLevel.item_id == item.id)
                 .order_by(InventoryLevel.as_of_date.desc())
                 .limit(30).all())
    sales = (db.session.query(SalesDaily)
             .filter(SalesDaily.item_id == item.id)
             .order_by(SalesDaily.sales_date.desc())
             .limit(30).all())
    inbound = (db.session.query(InboundOrder)
               .filter(InboundOrder.item_id == item.id)
               .order_by(InboundOrder.created_at.desc())
               .all())
    bulk = (db.session.query(BulkOrder)
            .filter(BulkOrder.item_id == item.id)
            .order_by(BulkOrder.created_at.desc())
            .all())
    recs = (db.session.query(Recommendation)
            .filter(Recommendation.item_id == item.id)
            .order_by(Recommendation.run_ts.desc())
            .limit(20).all())
    return render_template("item.html", item=item, inventory=inventory, sales=sales, inbound=inbound, bulk=bulk, recs=recs)

@app.route("/run", methods=["POST"])
def run_all():
    items = Item.query.all()
    for it in items:
        run_engine_for_item(it)
    db.session.commit()
    flash("Engine run completed for all items.", "success")
    return redirect(url_for("index"))

@app.route("/run/<uuid:item_id>", methods=["POST"])
def run_single(item_id):
    item = Item.query.get_or_404(item_id)
    run_engine_for_item(item)
    db.session.commit()
    flash(f"Engine run completed for {item.sku}.", "success")
    return redirect(url_for("item_detail", item_id=item.id))

@app.route("/recommendations")
def recommendations():
    recs = (db.session.query(Recommendation, Item)
            .join(Item, Item.id == Recommendation.item_id)
            .order_by(Recommendation.run_ts.desc())
            .limit(100).all())
    return render_template("recommendations.html", recs=recs)


@app.route("/add-item", methods=["POST"])
def add_item():
    sku = request.form["sku"].strip()
    name = request.form["name"].strip()
    rmin = int(request.form.get("reorder_min", 50))
    rmax = int(request.form.get("reorder_max", 70))
    db.session.add(Item(sku=sku, name=name, reorder_min=rmin, reorder_max=rmax))
    db.session.commit()
    flash("Item added.", "success")
    return redirect(url_for("index"))

@app.route("/add-inventory/<uuid:item_id>", methods=["POST"])
def add_inventory(item_id):
    item = Item.query.get_or_404(item_id)
    on_hand = int(request.form["on_hand"])
    # as_of_date = request.form.get("as_of_date") or date.today().isoformat()
    db.session.add(InventoryLevel(item_id=item.id, on_hand=on_hand))
    db.session.commit()
    flash("Inventory snapshot added.", "success")
    return redirect(url_for("item_detail", item_id=item.id))

@app.route("/add-sale/<uuid:item_id>", methods=["POST"])
def add_sale(item_id):
    item = Item.query.get_or_404(item_id)
    units = int(request.form["units_sold"])
    sales_date = request.form.get("sales_date") or date.today().isoformat()
    db.session.add(SalesDaily(item_id=item.id, units_sold=units, sales_date=sales_date))
    db.session.commit()
    flash("Daily sales added.", "success")
    return redirect(url_for("item_detail", item_id=item.id))

# @app.route("/add-bulk/<uuid:item_id>", methods=["POST"])
# def add_bulk(item_id):
#     item = Item.query.get_or_404(item_id)
#     qty = int(request.form["qty"])
#     due = request.form.get("due_date") or (date.today() + timedelta(days=1)).isoformat()
#     db.session.add(BulkOrder(item_id=item.id, qty=qty, due_date=due))
#     db.session.commit()
#     flash("Bulk order recorded.", "success")
#     return redirect(url_for("item_detail", item_id=item.id))

@app.route("/add-bulk/<uuid:item_id>", methods=["POST"])
def add_bulk(item_id):
    item = Item.query.get_or_404(item_id)
    qty = int(request.form["qty"])
    due_str = request.form.get("due_date")

    tomorrow = date.today() + timedelta(days=1)
    if due_str:
        due_date = date.fromisoformat(due_str)
        if due_date < tomorrow:
            flash("Bulk orders must be scheduled for tomorrow or later!", "error")
            return redirect(url_for("item_detail", item_id=item.id))
    else:
        due_date = tomorrow

    db.session.add(BulkOrder(item_id=item.id, qty=qty, due_date=due_date))
    db.session.commit()
    flash("Bulk order recorded.", "success")
    return redirect(url_for("item_detail", item_id=item.id))


@app.route("/receive-inbound/<uuid:order_id>", methods=["POST"])
def receive_inbound(order_id):
    o = InboundOrder.query.get_or_404(order_id)
    o.status = "received"
    curr = get_current_on_hand(o.item_id)
    db.session.add(InventoryLevel(item_id=o.item_id, on_hand=curr + o.qty, as_of_date=date.today()))
    db.session.commit()
    flash("Inbound marked received and inventory updated.", "success")
    return redirect(request.referrer or url_for("index"))

@app.route("/cancel-inbound/<uuid:order_id>", methods=["POST"])
def cancel_inbound(order_id):
    o = InboundOrder.query.get_or_404(order_id)
    o.status = "cancelled"
    db.session.commit()
    flash("Inbound order cancelled.", "success")
    return redirect(request.referrer or url_for("index"))

@app.route("/delete_item/<uuid:item_id>", methods=["POST"])
def delete_item(item_id):
    # delete all related data
    InventoryLevel.query.filter_by(item_id=item_id).delete()
    SalesDaily.query.filter_by(item_id=item_id).delete()
    InboundOrder.query.filter_by(item_id=item_id).delete()
    BulkOrder.query.filter_by(item_id=item_id).delete()
    Recommendation.query.filter_by(item_id=item_id).delete()
    RuleLog.query.filter_by(item_id=item_id).delete()
    Item.query.filter_by(id=item_id).delete()

    db.session.commit()
    flash("Item and all related data deleted.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(debug=True)
