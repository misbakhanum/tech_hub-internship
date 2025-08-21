import sqlite3

def migrate_add_batch_test_timing_id_to_user_result(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    try:
        # Check if column already exists
        cursor.execute("PRAGMA table_info(user_result);")
        columns = [info[1] for info in cursor.fetchall()]
        if 'batch_test_timing_id' not in columns:
            cursor.execute("ALTER TABLE user_result ADD COLUMN batch_test_timing_id INTEGER;")
            # Note: SQLite does not support adding foreign key constraints via ALTER TABLE
            # Foreign key constraint should be managed at application level or via table recreation
            conn.commit()
            print("Column 'batch_test_timing_id' added to 'user_result' table successfully.")
        else:
            print("Column 'batch_test_timing_id' already exists in 'user_result' table.")
    except sqlite3.OperationalError as e:
        print(f"Error during migration: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    db_path = "ncet/instance/ncet.db"
    migrate_add_batch_test_timing_id_to_user_result(db_path)
