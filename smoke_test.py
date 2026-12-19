"""Smoke-test harness for the Zoommer parser (no live API calls).

This script exercises the refactored architecture with a mocked API:
  1. DB model factory + table creation
  2. Session-based read-modify-write upsert
  3. Pagination + defensive extraction
  4. Price history: backfill, changes, products shared by categories
  5. Menu loop: price updates, empty prices, API errors, closed stdin
  6. Price history menu: search by id and name
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import contextlib  # noqa: E402
import io  # noqa: E402
from datetime import date  # noqa: E402
from unittest import mock  # noqa: E402

import requests  # noqa: E402

import db_model  # noqa: E402
import main  # noqa: E402
from db_conn import ConnectionDB  # noqa: E402


# ---------------------------------------------------------------------------
# Mock API
# ---------------------------------------------------------------------------
class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class FakeZoommerAPI:
    BASE_URL = "https://zoommer.ge"
    API_URL = "https://zoommer.ge/api/proxy/v1/Products/v3"

    def __init__(self, pages: list[dict]):
        self.pages = pages
        self._page_index = 0
        self.calls = []

    def _get(self, url, params):
        self.calls.append((url, params))
        page = self.pages[self._page_index % len(self.pages)]
        self._page_index += 1
        return FakeResponse(page)

    def get_products(self, params):
        return self._get(self.API_URL, params).json()


class StubAPI:
    """Returns one product with a configurable price, or raises an error."""

    def __init__(self, price=None, error=None):
        self.price = price
        self.error = error

    def get_products(self, params):
        if self.error:
            raise self.error
        return {"products": [{"id": 1, "name": "X", "price": self.price}]}


def _run_menu(api, db, inputs):
    """Run main.main() with scripted input and return its output."""
    out = io.StringIO()
    with (
        mock.patch.object(main, "ZoommerAPI", lambda: api),
        mock.patch.object(main, "ConnectionDB", lambda url: db),
        mock.patch("builtins.input", side_effect=inputs),
        contextlib.redirect_stdout(out),
    ):
        main.main()
    return out.getvalue()


def _test_pagination():
    from zoommer_class import Products

    size = Products.PAGE_SIZE
    items = [{"id": i, "name": f"P{i}", "price": 10.0} for i in range(size + 5)]
    for extra in ({"productsCount": len(items)}, {}):
        api = FakeZoommerAPI(
            [{"products": items[:size], **extra}, {"products": items[size:], **extra}]
        )
        data = Products(api, 1).fetch_filtered_data()
        assert [d["id"] for d in data] == [i["id"] for i in items]
        assert [params["Page"] for _, params in api.calls] == ["1", "2"]
        assert not {"MinPrice", "MaxPrice"} & set(api.calls[0][1])


def _test_history():
    db = ConnectionDB("sqlite:///:memory:")
    cats = ["Laptops", "Tablets", "Blades"]  # Blades has no table yet

    def history(product_id):
        with db.SessionLocal() as session:
            rows = (
                session.query(db_model.PriceHistory)
                .filter_by(product_id=product_id)
                .order_by(db_model.PriceHistory.index)
            )
            return [(r.price, r.date_field) for r in rows]

    # Database created before price_history existed
    old, newer, today = date(2026, 1, 1), date(2026, 2, 1), date.today()
    for cat, rows in {
        "Laptops": [(1, 100.0, newer), (2, 50.0, old)],
        "Tablets": [(1, 120.0, old), (2, 50.0, newer)],
    }.items():
        db.init_db(cat)
        with db.SessionLocal.begin() as session:
            for product_id, price, day in rows:
                session.add(
                    db.Item(id=product_id, name="X", price=price, date_field=day)
                )

    db.init_history(cats)
    db.init_history(cats)  # backfill must run only once
    assert history(1) == [(120.0, old), (100.0, newer)]
    assert history(2) == [(50.0, old)]

    # The same change seen through two categories is recorded once
    for cat in ("Laptops", "Tablets"):
        db.init_db(cat)
        db.upsert_products([{"id": 1, "name": "X", "price": 90.0}])
    assert history(1) == [(120.0, old), (100.0, newer), (90.0, today)]

    # An empty price is ignored; a return to an earlier price is recorded
    db.upsert_products([{"id": 1, "name": "X", "price": None}])
    db.upsert_products([{"id": 1, "name": "X", "price": 100.0}])
    assert [price for price, _ in history(1)] == [120.0, 100.0, 90.0, 100.0]


def _test_menu():
    db = ConnectionDB("sqlite:///:memory:")

    def stored_price():
        with db.SessionLocal() as session:
            return session.query(db.Item).filter_by(id=1).one().price

    out = _run_menu(StubAPI(price=100.0), db, ["1", "0"])
    assert "New Item" not in out, "the first load prints only the total"
    assert "Inserted: 1, Updated: 0" in out
    assert stored_price() == 100.0
    _run_menu(StubAPI(price=None), db, ["1", "0"])
    assert stored_price() == 100.0, "empty price must not overwrite a known one"
    out = _run_menu(StubAPI(price=90.0), db, ["1", "0"])
    assert stored_price() == 90.0
    assert "[1] X was 100.0 becomes 90.0" in out

    # Products that appear later are listed and marked as new
    api = FakeZoommerAPI(
        [
            {
                "products": [
                    {"id": 1, "name": "X", "price": 90.0},
                    {"id": 2, "name": "Y", "price": 70.0},
                ]
            }
        ]
    )
    out = _run_menu(api, db, ["1", "0"])
    assert "+New Item! [2] Y costs 70.0" in out
    assert out.count("New Item") == 1 and "New Price" not in out
    assert "New Item" not in _run_menu(api, db, ["1", "0"])

    error = requests.exceptions.JSONDecodeError("bad json", "", 0)
    out = _run_menu(StubAPI(error=error), db, ["1", "0"])
    assert "API request failed" in out
    assert "valid number" not in out
    assert "valid number" in _run_menu(StubAPI(), db, ["abc", "0"])

    # A closed stdin must end the loop instead of spinning forever
    _run_menu(StubAPI(), db, [EOFError()])


def _test_history_menu():
    db = ConnectionDB("sqlite:///:memory:")
    db.init_history([])
    db.init_db("Laptops")
    for price in (200.0, 150.0):
        db.upsert_products(
            [
                {"id": 11, "name": "Asus Vivobook 15", "price": price},
                {"id": 12, "name": "Asus Zenbook 100%", "price": 300.0},
            ]
        )

    choice = str(len(main.Products.CATS) + 1)

    def run(*inputs):
        return _run_menu(StubAPI(), db, [choice, *inputs, "0"])

    for out in (run("11"), run("BOOK asus", "11"), run("vivo")):
        assert "Asus Vivobook 15 (id 11)" in out
        assert "200.00\n" in out
        assert "150.00  -50.00 (-25.0%)" in out
    out = run("asus", "")
    assert "     11  Asus Vivobook 15" in out and "     12  Asus Zenbook" in out
    assert "Found: 2" in out and "(id " not in out
    assert out.index("Vivobook") < out.index("Zenbook"), "changed items go first"
    assert "(id 12)" in run("%")  # wildcards are matched literally
    assert "not in the search results" in run("asus", "999")
    for query in ("", "nokia", "999"):
        assert "No products found in the database" in run(query)
    assert "error" not in _run_menu(StubAPI(), db, [choice, EOFError()])


def _test():
    # 1. Model factory (real SQLAlchemy declarative models)
    model = db_model.get_item_model("Headset buds")
    assert model.__name__ == "Headset budsItem"
    assert model.__tablename__ == "headset_buds"

    # 2. DB connection + upsert (real in-memory SQLite)
    db = ConnectionDB("sqlite:///:memory:")
    db.Item = model
    model.__table__.create(bind=db.engine, checkfirst=True)
    db.init_history([])

    sample = [{"id": 1, "name": "a" * 80, "price": 100.0}]
    assert db.upsert_products(sample) == ([(1, "a" * 80, 100.0)], [])

    # Same id and price -> nothing changes
    assert db.upsert_products(sample) == ([], [])

    # Same id, new price -> update
    sample[0]["price"] = 90.0
    assert db.upsert_products(sample) == ([], [(1, "a" * 80, 100.0, 90.0)])

    # 3. Defensive extraction via mocked API (single short page -> no pagination)
    page1 = {
        "products": [
            {"id": 1, "name": "Headset 1", "price": 100.0},
            {"id": 2, "name": "Headset 2", "price": 200.0},
            {"name": "No ID item"},  # missing id -> should be skipped
        ]
    }

    api = FakeZoommerAPI([page1])
    from zoommer_class import Products

    scraper = Products(api, 1)
    data = scraper.fetch_filtered_data()
    assert len(data) == 2, f"expected 2 products (skipped no-id item), got {len(data)}"
    assert data[0] == {"id": 1, "name": "Headset 1", "price": 100.0}
    assert data[1] == {"id": 2, "name": "Headset 2", "price": 200.0}

    _test_pagination()
    _test_history()
    _test_menu()
    _test_history_menu()

    print("SMOKE TEST OK")
    print(f"  API calls: {len(api.calls)}")
    print("  DB upsert test: insert, repeat and price change")


if __name__ == "__main__":
    _test()
