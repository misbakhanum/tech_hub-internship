import sqlite3

def migrate_fix_batch_test_timing_schema(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    try:
        # Get current columns of batch_test_timing
        cursor.execute("PRAGMA table_info(batch_test_timing);")
        columns = [info[1] for info in cursor.fetchall()]

        # Check if start_time column exists
        if 'start_time' in columns:
            print("Found 'start_time' column in batch_test_timing, proceeding with migration...")

            # Create a new temporary table with correct schema (using test_start_time instead of start_time)
            cursor.execute("""
                CREATE TABLE batch_test_timing_new (
                    id INTEGER PRIMARY KEY,
                    batch_id INTEGER NOT NULL,
                    test_title TEXT,
                    test_start_time DATETIME,
                    test_end_time DATETIME,
                    mcq_start_time DATETIME,
                    mcq_end_time DATETIME,
                    coding_start_time DATETIME,
                    coding_end_time DATETIME,
                    FOREIGN KEY(batch_id) REFERENCES batch(id)
                );
            """)

            # Copy data from old table to new table, mapping start_time to test_start_time
            cursor.execute("""
                INSERT INTO batch_test_timing_new (id, batch_id, test_title, test_start_time, test_end_time, mcq_start_time, mcq_end_time, coding_start_time, coding_end_time)
                SELECT id, batch_id, test_title, start_time, test_end_time, mcq_start_time, mcq_end_time, coding_start_time, coding_end_time
                FROM batch_test_timing;
            """)

            # Drop old table
            cursor.execute("DROP TABLE batch_test_timing;")

            # Rename new table to batch_test_timing
            cursor.execute("ALTER TABLE batch_test_timing_new RENAME TO batch_test_timing;")

            conn.commit()
            print("Migration completed: 'start_time' column replaced with 'test_start_time'.")
        else:
            print("No 'start_time' column found in batch_test_timing. No migration needed.")
    except sqlite3.Error as e:
        print(f"Error during migration: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    db_path = "ncet/instance/ncet.db"
    migrate_fix_batch_test_timing_schema(db_path)
