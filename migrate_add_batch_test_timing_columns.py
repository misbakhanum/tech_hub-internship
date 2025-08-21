import sqlite3

def migrate_add_batch_test_timing_columns(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    try:
        # Check existing columns in batch_test_timing
        cursor.execute("PRAGMA table_info(batch_test_timing);")
        columns = [info[1] for info in cursor.fetchall()]

        # Add missing columns if they do not exist
        if 'test_start_time' not in columns:
            cursor.execute("ALTER TABLE batch_test_timing ADD COLUMN test_start_time DATETIME;")
        if 'test_end_time' not in columns:
            cursor.execute("ALTER TABLE batch_test_timing ADD COLUMN test_end_time DATETIME;")
        if 'mcq_start_time' not in columns:
            cursor.execute("ALTER TABLE batch_test_timing ADD COLUMN mcq_start_time DATETIME;")
        if 'mcq_end_time' not in columns:
            cursor.execute("ALTER TABLE batch_test_timing ADD COLUMN mcq_end_time DATETIME;")
        if 'coding_start_time' not in columns:
            cursor.execute("ALTER TABLE batch_test_timing ADD COLUMN coding_start_time DATETIME;")
        if 'coding_end_time' not in columns:
            cursor.execute("ALTER TABLE batch_test_timing ADD COLUMN coding_end_time DATETIME;")

        conn.commit()
        print("Missing timing columns added successfully to batch_test_timing table.")
    except sqlite3.OperationalError as e:
        print(f"Error during migration: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    db_path = "ncet/instance/ncet.db"
    migrate_add_batch_test_timing_columns(db_path)
