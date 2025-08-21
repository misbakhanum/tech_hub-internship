import sqlite3

def migrate_add_batch_timing_columns(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    try:
        # Add missing timing columns to batch table
        cursor.execute("ALTER TABLE batch ADD COLUMN mcq_start_time DATETIME;")
        cursor.execute("ALTER TABLE batch ADD COLUMN mcq_end_time DATETIME;")
        cursor.execute("ALTER TABLE batch ADD COLUMN coding_start_time DATETIME;")
        cursor.execute("ALTER TABLE batch ADD COLUMN coding_end_time DATETIME;")
        conn.commit()
        print("Columns 'mcq_start_time', 'mcq_end_time', 'coding_start_time', 'coding_end_time' added successfully to batch table.")
    except sqlite3.OperationalError as e:
        print(f"Error during migration: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    db_path = "ncet/instance/ncet.db"
    migrate_add_batch_timing_columns(db_path)
