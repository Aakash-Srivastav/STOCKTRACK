import collections
import collections.abc

if not hasattr(collections, 'Mapping'):
    collections.Mapping = collections.abc.Mapping

from experta import *

from experta import KnowledgeEngine, Fact, Rule, Field, MATCH, AS, P
from datetime import date, timedelta

class State(Fact):
    """Working state for a single SKU."""
    sku = Field(str)
    item_id = Field(object)
    on_hand = Field(int)
    avg_daily_sales = Field(int)  # use 7-day avg; if None => treat as 0
    base_min = Field(int)
    base_max = Field(int)
    bulk_next_day = Field(int)  # 0 if none, else qty

class SmartStockEngine(KnowledgeEngine):
    def __init__(self, log_fn=None):
        super().__init__()
        self.target_min = None
        self.target_max = None
        self.recommendation = None
        self.logs = []
        self.log_fn = log_fn or (lambda *args, **kwargs: None)

    def _log(self, rule_name, fired, note=""):
        self.logs.append((rule_name, fired, note))
        self.log_fn(rule_name, fired, note)

    @Rule(State(avg_daily_sales=P(lambda s: s is not None and s > 15)),
          salience=50)
    def increase_range_for_high_sales(self):
        self.target_min = 60
        self.target_max = 80
        self._log("IncreaseRangeHighSales(>15)", True, f"target={self.target_min}-{self.target_max}")

    @Rule(State(avg_daily_sales=P(lambda s: s is not None and s < 10)),
          salience=45)
    def reduce_range_for_low_sales(self):
        if self.target_min is None:
            self.target_min = 40
            self.target_max = 60
            self._log("ReduceRangeLowSales(<10)", True, f"target={self.target_min}-{self.target_max}")

    @Rule(State(avg_daily_sales=P(lambda s: s is None or (s >= 10 and s <= 15)),
                base_min=MATCH.bmin, base_max=MATCH.bmax),
          salience=40)
    def keep_base_range(self, bmin, bmax):
        if self.target_min is None:
            self.target_min = bmin
            self.target_max = bmax
            self._log("KeepBaseRange(10-15 or None)", True, f"target={self.target_min}-{self.target_max}")

    @Rule(State(bulk_next_day=P(lambda q: q is not None and q >= 15), on_hand=MATCH.onh),
          salience=30)
    def next_day_bulk(self, onh):
        self.recommendation = ("bulk_inbound", {"bulk_qty": self.facts[1]['bulk_next_day'],
                                                "reason": "Next-day bulk order >=15"})
        self._log("BulkOrderRule(>=15)", True, f"bulk_qty={self.facts[1]['bulk_next_day']}")
        self.halt()

    @Rule(State(), salience=20)
    def buy_if_below_min(self):
        if self.target_min is None or self.target_max is None:
            return
        st = self.facts[1]
        onh = st['on_hand']
        if onh < self.target_min:
            buy_to = self.target_max
            qty = max(0, buy_to - onh)
            self.recommendation = ("buy", {"buy_qty": qty, "target_min": self.target_min, "target_max": self.target_max})
            self._log("BuyBelowMin", True, f"on_hand={onh}, buy_qty={qty}")
            self.halt()

    @Rule(State(), salience=15)
    def stop_if_above_max(self):
        if self.target_min is None or self.target_max is None:
            return
        st = self.facts[1]
        onh = st['on_hand']
        if onh > self.target_max:
            self.recommendation = ("stop_inbound", {"reason": f"on_hand({onh}) > target_max({self.target_max})"})
            self._log("StopInboundAboveMax", True, f"on_hand={onh}")
            self.halt()

    @Rule(State(), salience=5)
    def hold_default(self):
        if self.recommendation is None:
            self.recommendation = ("hold", {"target_min": self.target_min, "target_max": self.target_max})
            self._log("HoldDefault", True, f"target={self.target_min}-{self.target_max}")
            self.halt()
