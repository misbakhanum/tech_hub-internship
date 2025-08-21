import sqlite3

def migrate_batch_table(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    try:
        # Create new table with new columns
        cursor.execute("""
            CREATE TABLE batch_temp (
                id INTEGER PRIMARY KEY,
                name TEXT UNIQUE NOT NULL,
                test_start_time DATETIME,
                test_end_time DATETIME
            );
        """)
        # Copy data from old table to new table, setting NULL for new columns
        cursor.execute("""
            INSERT INTO batch_temp (id, name)
            SELECT id, name FROM batch;
        """)
        # Drop old table
        cursor.execute("DROP TABLE batch;")
        # Rename new table
        cursor.execute("ALTER TABLE batch_temp RENAME TO batch;")
        conn.commit()
        print("Batch table migrated successfully with new columns.")
    except sqlite3.OperationalError as e:
        print(f"Error during migration: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    db_path = "ncet/instance/ncet.db"
    migrate_batch_table(db_path)
