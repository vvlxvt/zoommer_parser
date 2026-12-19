from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker
from datetime import date
from db_model import PriceHistory, get_item_model


class ConnectionDB:
    def __init__(self, url):
        self.url = url
        # SQLite uses SingletonThreadPool by default, which does not accept
        # pool_size/max_overflow/pool_timeout. Pass them only for
        # non-SQLite engines (e.g. PostgreSQL).
        if url.startswith("sqlite"):
            self.engine = create_engine(
                url, echo=False, connect_args={"check_same_thread": False}
            )
        else:
            self.engine = create_engine(
                url,
                echo=False,
                pool_size=10,
                max_overflow=20,
                pool_timeout=30,
            )
        self.SessionLocal = sessionmaker(
            autocommit=False, autoflush=True, bind=self.engine
        )

    def get_session(self):
        """Создание новой сессии"""
        return self.SessionLocal()

    def init_db(self, category):
        """Инициализация базы данных и создание всех таблиц"""
        self.Item = get_item_model(category)
        self.Item.__table__.create(bind=self.engine, checkfirst=True)
        print(f"таблица {self.Item.__name__} создана")

    def update_table(self, product):
        with self.SessionLocal() as session:
            session.merge(product)
            session.commit()

    def init_history(self, categories):
        """
        Создаёт таблицу истории цен. Если она пуста, переносит в неё
        текущие цены из уже существующих таблиц категорий.
        """
        PriceHistory.__table__.create(bind=self.engine, checkfirst=True)
        with self.SessionLocal() as session:
            if session.query(PriceHistory).first() is not None:
                return
            existing_tables = set(inspect(self.engine).get_table_names())
            rows = []
            for category in categories:
                model = get_item_model(category)
                if model.__tablename__ in existing_tables:
                    rows += session.query(
                        model.date_field, model.id, model.price
                    ).filter(model.price.is_not(None))
            last_prices = {}
            for day, product_id, price in sorted(tuple(r) for r in rows):
                if last_prices.get(product_id) != price:
                    last_prices[product_id] = price
                    session.add(
                        PriceHistory(
                            product_id=product_id, price=price, date_field=day
                        )
                    )
            session.commit()

    @staticmethod
    def _record_price(session, product_id, price):
        """Добавляет цену в историю, если она отличается от последней."""
        last = (
            session.query(PriceHistory)
            .filter_by(product_id=product_id)
            .order_by(PriceHistory.index.desc())
            .first()
        )
        if last is None or last.price != price:
            session.add(
                PriceHistory(
                    product_id=product_id, price=price, date_field=date.today()
                )
            )

    def upsert_products(
        self, products: list[dict]
    ) -> tuple[int, list[tuple[str, float, float]]]:
        """
        Вставляет новые товары, обновляет изменившиеся цены и пишет историю
        цен одной транзакцией. Записи без id, названия или цены пропускаются,
        поэтому пустая цена от API не затирает известную.
        Возвращает (количество_вставленных, [(название, старая, новая цена)]).
        """
        inserted = 0
        changes = []
        with self.SessionLocal.begin() as session:
            for item in products:
                item_id = item.get("id")
                name = item.get("name")
                price = item.get("price")

                if item_id is None or name is None or price is None:
                    continue

                existing = session.query(self.Item).filter_by(id=item_id).first()
                if existing is None:
                    session.add(
                        self.Item(
                            id=item_id,
                            date_field=date.today(),
                            name=name[:80],
                            price=price,
                        )
                    )
                    inserted += 1
                elif existing.price != price:
                    changes.append((existing.name, existing.price, price))
                    existing.price = price
                    existing.date_field = date.today()

                self._record_price(session, item_id, price)

        return inserted, changes

    def upload_from_base(self, cat: str, id: int):
        session = self.get_session()
        request_class = get_item_model(cat)
        product = session.query(request_class).filter_by(id=id).first()
        return product

    def check_prices(self, category):
        pass
