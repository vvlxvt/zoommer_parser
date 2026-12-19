import requests

from config import ZoommerAPI
from db_conn import ConnectionDB
from zoommer_class import Products


def main():
    api = ZoommerAPI()
    menu = "\n".join(f"{i}. {cat}" for i, cat in enumerate(Products.CATS, 1))

    while True:
        print(f"\n--- Zoommer Product Scraper ---")
        print(f"Select a category:\n{menu}")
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
            if not (1 <= choice <= len(Products.CATS)):
                print("Invalid selection. Please choose a number from the list.")
                continue

            scraper = Products(api, choice)
            data = scraper.fetch_filtered_data()

            if not data:
                print("No products found in this category.")
                continue

            db = ConnectionDB("sqlite:///zoommer.db")
            category = scraper.category_name
            db.init_history(Products.CATS)
            db.init_db(category)

            inserted, changes = db.upsert_products(data)
            for name, old_price, new_price in changes:
                print(
                    f"!New Price! {name[:30]} was {old_price} becomes {new_price}"
                )
            print(f"Inserted: {inserted}, Updated: {len(changes)}")

        except requests.RequestException as e:
            print(f"API request failed: {e}")
        except Exception as e:
            print(f"An error occurred: {e}")


if __name__ == "__main__":
    main()
