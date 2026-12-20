def find_orders(db, customer):
    return db.execute("SELECT * FROM orders WHERE customer = ?", (customer,)).fetchall()


def count_items(cursor, category):
    cursor.execute("SELECT COUNT(*) FROM items WHERE category = %s", (category,))
    return cursor.fetchone()[0]
