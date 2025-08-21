import sqlite3

def add_test_time_columns(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    try:
        cursor.execute("ALTER TABLE batch ADD COLUMN test_start_time DATETIME;")
        cursor.execute("ALTER TABLE batch ADD COLUMN test_end_time DATETIME;")
        conn.commit()
        print("Columns 'test_start_time' and 'test_end_time' added successfully to batch table.")
    except sqlite3.OperationalError as e:
        print(f"Error: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    db_path = "ncet/instance/ncet.db"
    add_test_time_columns(db_path)
