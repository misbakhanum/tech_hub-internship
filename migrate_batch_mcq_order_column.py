import sqlite3

def migrate_batch_mcq_order_column(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    try:
        # Create new table with 'order' column
        cursor.execute("""
            CREATE TABLE batch_mcq_temp (
                batch_id INTEGER NOT NULL,
                mcq_id INTEGER NOT NULL,
                "order" INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (batch_id, mcq_id),
                FOREIGN KEY(batch_id) REFERENCES batch(id),
                FOREIGN KEY(mcq_id) REFERENCES mcq(id)
            );
        """)
        # Copy data from old table to new table, setting order to 0
        cursor.execute("""
            INSERT INTO batch_mcq_temp (batch_id, mcq_id, "order")
            SELECT batch_id, mcq_id, 0 FROM batch_mcq;
        """)
        # Drop old table
        cursor.execute("DROP TABLE batch_mcq;")
        # Rename new table
        cursor.execute("ALTER TABLE batch_mcq_temp RENAME TO batch_mcq;")
        conn.commit()
        print("batch_mcq table migrated successfully with 'order' column.")
    except sqlite3.OperationalError as e:
        print(f"Error during migration: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    db_path = "ncet/instance/ncet.db"
    migrate_batch_mcq_order_column(db_path)
