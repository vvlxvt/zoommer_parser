"""Smoke-test harness for the Zoommer parser (no live API calls).

This script exercises the refactored architecture with a mocked API:
  1. DB model factory + table creation
  2. Session-based read-modify-write upsert
  3. Pagination + defensive extraction
  4. Menu loop: price updates, empty prices, API errors, closed stdin
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import contextlib  # noqa: E402
import io  # noqa: E402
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


def _test_menu():
    db = ConnectionDB("sqlite:///:memory:")

    def stored_price():
        with db.SessionLocal() as session:
            return session.query(db.Item).filter_by(id=1).one().price

    _run_menu(StubAPI(price=100.0), db, ["1", "0"])
    assert stored_price() == 100.0
    _run_menu(StubAPI(price=None), db, ["1", "0"])
    assert stored_price() == 100.0, "empty price must not overwrite a known one"
    out = _run_menu(StubAPI(price=90.0), db, ["1", "0"])
    assert stored_price() == 90.0
    assert "was 100.0 becomes 90.0" in out

    error = requests.exceptions.JSONDecodeError("bad json", "", 0)
    out = _run_menu(StubAPI(error=error), db, ["1", "0"])
    assert "API request failed" in out
    assert "valid number" not in out
    assert "valid number" in _run_menu(StubAPI(), db, ["abc", "0"])

    # A closed stdin must end the loop instead of spinning forever
    _run_menu(StubAPI(), db, [EOFError()])


def _test():
    # 1. Model factory (real SQLAlchemy declarative models)
    model = db_model.get_item_model("Headset buds")
    assert model.__name__ == "Headset budsItem"
    assert model.__tablename__ == "headset_buds"

    # 2. DB connection + upsert (real in-memory SQLite)
    db = ConnectionDB("sqlite:///:memory:")
    db.Item = model
    model.__table__.create(bind=db.engine, checkfirst=True)

    sample = [{"id": 1, "name": "a" * 80, "price": 100.0}]
    inserted, updated = db.upsert_products(sample)
    assert (inserted, updated) == (1, 0), (inserted, updated)

    # Re-insert same id -> should be an update
    inserted, updated = db.upsert_products(sample)
    assert (inserted, updated) == (0, 1), (inserted, updated)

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
    _test_menu()

    print("SMOKE TEST OK")
    print(f"  API calls: {len(api.calls)}")
    print(f"  DB upsert test: inserted=1 updated=0 (repeat: inserted=0 updated=1)")


if __name__ == "__main__":
    _test()
