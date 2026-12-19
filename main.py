import requests

from config import ZoommerAPI
from db_conn import ConnectionDB
from zoommer_class import Products

DB_URL = "sqlite:///zoommer.db"
MAX_MATCHES = 20


def print_history(db, product_id, name):
    print(f"\n{name} (id {product_id})")
    previous = None
    for day, price in db.get_history(product_id):
        line = f"  {day}  {price:>9.2f}"
        if previous:
            diff = price - previous
            line += f"  {diff:+.2f} ({diff / previous:+.1%})"
        print(line)
        previous = price


def show_history(db):
    query = input("Product ID or part of the name: ").strip()
    matches = db.find_products(Products.CATS, query)
    if not matches:
        print("No products found in the database.")
        return
    if len(matches) > 1:
        print(f"Found: {len(matches)}")
        print(f"{'ID':>7}  {'Name':<60}  Price changes")
        for product_id, name, records in matches[:MAX_MATCHES]:
            print(f"{product_id:>7}  {name[:60]:<60}  {max(records - 1, 0)}")
        if len(matches) > MAX_MATCHES:
            print(f"Only the first {MAX_MATCHES} are shown, refine the name to see others.")
        answer = input("Product ID (Enter to go back): ").strip()
        if not answer:
            return
        matches = [m for m in matches if str(m[0]) == answer]
        if not matches:
            print("This ID is not in the search results.")
            return
    product_id, name, _ = matches[0]
    print_history(db, product_id, name)


def main():
    api = ZoommerAPI()
    menu = "\n".join(f"{i}. {cat}" for i, cat in enumerate(Products.CATS, 1))
    history_choice = len(Products.CATS) + 1

    while True:
        print(f"\n--- Zoommer Product Scraper ---")
        print(f"Select a category:\n{menu}")
        print(f"{history_choice}. Price history")
        print("0. Exit")

        try:
            choice = int(input(">> "))
        except ValueError:
            print("Please enter a valid number.")
            continue
        except EOFError:
            # stdin закрыт, вводить больше нечего
            break

        try:
            if choice == 0:
                break
            if choice == history_choice:
                db = ConnectionDB(DB_URL)
                db.init_history(Products.CATS)
                show_history(db)
                continue
            if not (1 <= choice <= len(Products.CATS)):
                print("Invalid selection. Please choose a number from the list.")
                continue

            scraper = Products(api, choice)
            data = scraper.fetch_filtered_data()

            if not data:
                print("No products found in this category.")
                continue

            db = ConnectionDB(DB_URL)
            category = scraper.category_name
            db.init_history(Products.CATS)
            db.init_db(category)

            first_load = db.is_empty()
            inserted, changes = db.upsert_products(data)
            for product_id, name, old_price, new_price in changes:
                print(
                    f"!New Price! [{product_id}] {name[:30]} was "
                    f"{old_price} becomes {new_price}"
                )
            # При первой загрузке категории новые все товары, список не нужен
            if not first_load:
                for product_id, name, price in inserted:
                    print(f"+New Item! [{product_id}] {name[:60]} costs {price}")
            print(f"Inserted: {len(inserted)}, Updated: {len(changes)}")

        except EOFError:
            break
        except requests.RequestException as e:
            print(f"API request failed: {e}")
        except Exception as e:
            print(f"An error occurred: {e}")


if __name__ == "__main__":
    main()
