from sqlalchemy import Integer, String, Date
from sqlalchemy.orm import declarative_base, Mapped, mapped_column
from datetime import date
from typing import Optional

Base = declarative_base()
MODEL_CACHE = {}


class ItemBase(Base):
    __abstract__ = True  # Делаем класс абстрактным
    index: Mapped[int] = mapped_column(primary_key=True)
    date_field: Mapped[date] = mapped_column(Date)
    id: Mapped[int] = mapped_column(Integer, index=True)  # Индексируем столбец id
    name: Mapped[str] = mapped_column(String(80))
    price: Mapped[Optional[float]]

    def __repr__(self) -> str:
        return f"Product(id={self.id!r}, name={self.name!r}, price={self.price!r})"


class PriceHistory(Base):
    """История цен: одна запись на каждое изменение цены товара.

    Товар может входить в несколько категорий, поэтому история общая
    и привязана к id товара, а не к таблице категории.
    """

    __tablename__ = "price_history"
    index: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(Integer, index=True)
    price: Mapped[float]
    date_field: Mapped[date] = mapped_column(Date)

    def __repr__(self) -> str:
        return (
            f"PriceHistory(product_id={self.product_id!r}, "
            f"price={self.price!r}, date={self.date_field!r})"
        )


def get_item_model(category: str):

    if category in MODEL_CACHE:
        return MODEL_CACHE[category]
    class_name = f"{category.capitalize()}Item"
    table_name = category.lower().replace(" ", "_")
    attrs = {
        "__tablename__": table_name,
    }
    model = type(class_name, (ItemBase,), attrs)
    MODEL_CACHE[category] = model
    return model
