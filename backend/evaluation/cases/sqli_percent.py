def count_items(cursor, category):
    cursor.execute("SELECT COUNT(*) FROM items WHERE category = '%s'" % category)
    return cursor.fetchone()[0]
