import sqlite3

def add_test_title_column(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    try:
        cursor.execute("ALTER TABLE batch ADD COLUMN test_title VARCHAR(200);")
        conn.commit()
        print("Column 'test_title' added successfully to batch table.")
    except sqlite3.OperationalError as e:
        print(f"Error: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    db_path = "ncet/instance/ncet.db"
    add_test_title_column(db_path)
