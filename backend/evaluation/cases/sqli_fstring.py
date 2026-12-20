def find_orders(db, customer):
    sql = f"SELECT * FROM orders WHERE customer = '{customer}'"
    return db.execute(sql).fetchall()
